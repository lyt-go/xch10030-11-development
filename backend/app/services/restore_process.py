"""修复实施领域服务。

在通用状态流转之外，承载青铜鼎加固返工的签核权限规则：
- 返工在保存（结工）前核验签核权限，未取得有效工艺凭证的人被阻止越权完工；
- 签核权限必须同时匹配 操作人、具体工艺、经办时的指导资格（由 craft_credential 三维匹配）；
- 初次施工的签核原件（初施工签核人/签章编号/原交验记录）只读留痕，
  不会因为返工期间指导资格变化而更换签发人；
- 修复实施根据工艺签核凭证为本次返工安排唯一能签核的指导人；
- 两位合格指导人可同时申请接手，申请进入签核交接单留痕；
  改派只新增单据、不覆盖旧单据，任何改派都能查回之前的开始办理凭据。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.craft_credential import eligible_instructors, find_valid_credential
from app.store import store


# 初次施工签核原件字段：任何返工动作都不得改写
INITIAL_SIGNOFF_FIELDS = ("初施工签核人", "初施工签章编号", "原交验记录")
# 馆外工坊现场签核：持有效到场凭据（迟到凭据已受理）的合格指导人成为唯一签核人
ON_SITE_HANDOFF_TYPE = "迟到凭据"


class RestoreProcessService(BaseModuleService):
    MODULE = "restore_process"
    ENTITY = "实施记录"
    OPERATION_TERM = "开始实施"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "关联方案", "操作步骤", "使用材料", "操作效果", "前后影像", "操作人", "操作日期",
        "初施工签核人", "初施工签章编号", "原交验记录", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联方案", "操作步骤", "使用材料"]
    STATUS_ORDER = ["待实施", "实施中", "已完成", "需返工", "返工待指派", "返工实施中"]
    ACTION_RULES = {
        "开始实施": "实施中",
        "完成步骤": "已完成",
        "记录效果": "需返工",
        "返工重做": "待实施",
        "领取返工": "返工待指派",
        "申请接手": "返工待指派",
        "指派签核": "返工实施中",
        "返工结工": "已完成",
    }
    NEGATIVE_ACTIONS = []

    # ── 跨模块动作：申请接手需要同时写签核交接单，不能放在单个 store.edit 事务里 ──
    def run_action(
        self,
        entry_id: int,
        action: str,
        actor: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "申请接手":
            return self._apply_takeover(entry_id, actor)
        if action == "指派签核":
            return self._assign_signer(entry_id)
        with store.edit(self.MODULE):
            return self._run_action(entry_id, action, actor=actor, extra=extra)

    def _run_action(
        self,
        entry_id: int,
        action: str,
        actor: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "领取返工":
            return self._claim_rework(entry)
        if action == "返工结工":
            return self._complete_rework(entry, actor)

        # 通用动作沿用基类状态机；初次施工签核原件只读保护
        before = {field: entry.get(field) for field in INITIAL_SIGNOFF_FIELDS}
        result, message = super()._run_action(entry_id, action, actor=actor, extra=extra)
        if result is not None:
            for field, value in before.items():
                result[field] = value
        return result, message

    # ── 1. 领取返工：馆外工坊按原申请续办，未指定签核人 ──
    def _claim_rework(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") != "需返工":
            return None, f"当前状态为「{entry.get('status')}」，仅「需返工」记录可领取返工"
        entry["status"] = "返工待指派"
        entry["pending"] = True
        entry["abnormal"] = True
        return entry, "返工已领取，等待合格指导人申请接手并指派签核"

    # ── 2. 申请接手：合格指导人同时可申请，写入签核交接单（开始办理凭据）──
    def _apply_takeover(self, entry_id: int, actor: str | None) -> tuple[dict[str, Any] | None, str]:
        instructor = (actor or "").strip()
        if not instructor:
            return None, "申请接手必须登记经办人（指导人姓名）"

        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") not in ("返工待指派", "返工实施中"):
            return None, f"当前状态为「{entry.get('status')}」，返工未在受理窗口，无法申请接手"

        operator = str(entry.get("操作人", "")).strip()
        craft = self._craft_of(entry)
        # 三维匹配预检：没有有效工艺凭证的指导人不能受理
        credential = find_valid_credential(operator, craft, instructor)
        if credential is None:
            return None, (
                f"{instructor} 未取得操作人{operator}在工艺「{craft}」项下的有效工艺签核凭证，"
                "无权受理本次返工接手"
            )

        handoff_rows = store.rows("signoff_handoff")
        ref = self._handoff_ref(entry)
        # 受理窗口内同一指导人不重复开单；进入实施阶段后的再次申请视为改派，
        # 允许新开单据，历史开始办理凭据一律保留可查回
        if entry.get("status") == "返工待指派":
            duplicate = next(
                (row for row in handoff_rows
                 if row.get("单据类型") == "开始办理凭据"
                 and str(row.get("关联实施", "")) == ref
                 and str(row.get("指导人", "")).strip() == instructor
                 and row.get("status") != "已归档"),
                None,
            )
            if duplicate is not None:
                return None, f"{instructor} 已提交过本次返工的接手申请（{duplicate.get('单据编号')}），请勿重复受理"

        next_id = max((int(row.get("id", 0)) for row in handoff_rows), default=0) + 1
        next_no = f"HANDOFF-{next_id:03d}"
        reassignment = entry.get("status") == "返工实施中"
        record = {
            "id": next_id,
            "status": "已受理",
            "pending": False,
            "abnormal": False,
            "单据编号": next_no,
            "单据类型": "开始办理凭据",
            "关联实施": ref,
            "经办人": instructor,
            "指导人": instructor,
            "凭据说明": (
                f"{'改派申请：' if reassignment else ''}{instructor}申请接手{self._title(entry)}，"
                f"凭证{credential.get('凭证编号')}核验通过"
            ),
            "办理日期": "2026-12-04",
            "来源单据": str(entry.get("原交验记录") or ""),
            "备注说明": "原检验包实做证据仍有效；本凭据永久留档，改派后仍可查回",
        }
        with store.edit("signoff_handoff"):
            store.rows("signoff_handoff").append(record)
        return entry, f"{instructor} 的接手申请已受理并生成开始办理凭据{next_no}，等待指派签核"

    # ── 3. 指派签核：依据工艺签核凭证安排本次返工唯一能签核的指导人 ──
    def _assign_signer(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "返工待指派":
            return None, f"当前状态为「{entry.get('status')}」，仅「返工待指派」可指派签核"

        operator = str(entry.get("操作人", "")).strip()
        craft = self._craft_of(entry)
        credentials = eligible_instructors(operator, craft)
        if not credentials:
            return None, f"操作人{operator}在工艺「{craft}」项下没有任何有效凭证，无法指派签核人"

        handoff_rows = store.rows("signoff_handoff")
        ref = self._handoff_ref(entry)
        on_site = {
            str(row.get("指导人", "")).strip()
            for row in handoff_rows
            if row.get("单据类型") == ON_SITE_HANDOFF_TYPE
            and str(row.get("关联实施", "")) == ref
            and row.get("status") == "已受理"
        }
        applicants = {
            str(row.get("指导人", "")).strip()
            for row in handoff_rows
            if row.get("单据类型") == "开始办理凭据"
            and str(row.get("关联实施", "")) == ref
            and row.get("status") == "已受理"
        }

        # 已提出受理、且持有效到场凭据可在馆外工坊现场签核者，为唯一签核人
        candidates = [
            row for row in credentials
            if str(row.get("指导人", "")).strip() in on_site
            and str(row.get("指导人", "")).strip() in applicants
        ]
        if not candidates:
            return None, (
                "申请人中无人同时具备有效到场凭据，无法确定唯一签核人；"
                "请先由可到场的合格指导人送回到场凭据并申请接手"
            )
        if len(candidates) > 1:
            names = "、".join(row.get("指导人", "") for row in candidates)
            return None, f"存在{len(candidates)}位可现场签核的指导人（{names}），不满足唯一签核人条件"

        chosen = candidates[0]
        signer = str(chosen.get("指导人", "")).strip()
        others = sorted(
            str(row.get("指导人", "")).strip()
            for row in credentials
            if str(row.get("指导人", "")).strip() != signer
        )

        # 先落实施记录（独立事务），再补交接单；旧单据一律保留可查回
        with store.edit(self.MODULE):
            target = store.find(self.MODULE, entry_id)
            target["status"] = "返工实施中"
            target["pending"] = True
            target["abnormal"] = True
            target["指派签核人"] = signer
            target["匹配凭证编号"] = chosen.get("凭证编号")
            snapshot = {field: target.get(field) for field in INITIAL_SIGNOFF_FIELDS}

        with store.edit("signoff_handoff"):
            rows = store.rows("signoff_handoff")
            next_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            rows.append({
                "id": next_id,
                "status": "已受理",
                "pending": False,
                "abnormal": False,
                "单据编号": f"HANDOFF-{next_id:03d}",
                "单据类型": "签核指派单",
                "关联实施": ref,
                "经办人": signer,
                "指导人": signer,
                "凭据说明": f"依据凭证{chosen.get('凭证编号')}指派{signer}为本次返工唯一签核人",
                "办理日期": "2026-12-04",
                "来源单据": "、".join(sorted(applicants)) or ref,
                "备注说明": (
                    "另一位合格指导人后续可凭复验等候单申请复验；"
                    "历次开始办理凭据保留未删，可随时查回"
                    + (f"；其他合格指导人：{'、'.join(others)}" if others else "")
                ),
            })

        message = f"已指派{signer}为本次返工唯一签核人（凭证{chosen.get('凭证编号')}）"
        if others:
            message += f"；另一位合格指导人{'、'.join(others)}转入复验等候，可后续申请复验"
        refreshed = store.find(self.MODULE, entry_id)
        for field, value in snapshot.items():
            refreshed[field] = value
        return refreshed, message

    # ── 4. 返工结工：保存前核验签核权限，阻止无有效凭证者越权完工 ──
    def _complete_rework(
        self, entry: dict[str, Any], actor: str | None
    ) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") != "返工实施中":
            return None, f"当前状态为「{entry.get('status')}」，仅「返工实施中」可办理返工结工"
        signer = (actor or "").strip()
        if not signer:
            return None, "返工结工必须登记办理结工的指导人，以便核验签核权限"

        operator = str(entry.get("操作人", "")).strip()
        craft = self._craft_of(entry)
        assigned = str(entry.get("指派签核人", "")).strip()
        if assigned and signer != assigned:
            return None, (
                f"{signer} 不是本次返工的指派签核人（指派签核人：{assigned}），"
                "越权结工已被阻止"
            )

        credential = find_valid_credential(operator, craft, signer)
        if credential is None:
            return None, (
                f"结工被拦截：{signer} 未取得操作人{operator}在工艺「{craft}」项下、"
                "经办时指导资格有效的工艺签核凭证，不能越权完工"
            )

        entry["status"] = "已完成"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["结工签核人"] = signer
        entry["结工凭证编号"] = credential.get("凭证编号")
        # 初次施工签核原件维持原签发人与原签章，绝不因返工更换
        return entry, (
            f"签核权限核验通过（凭证{credential.get('凭证编号')}），返工已结工；"
            f"初次施工签核原件仍为{entry.get('初施工签核人')}/{entry.get('初施工签章编号')}"
        )

    # ── 辅助 ──
    @staticmethod
    def _craft_of(entry: dict[str, Any]) -> str:
        """从关联方案回溯本次返工对应的具体修复工艺。"""
        plan_ref = str(entry.get("关联方案", ""))
        for plan in store.rows("restore_plan"):
            title = str(plan.get("关联藏品", ""))
            if title and title in plan_ref:
                return str(plan.get("修复工艺", "")).strip()
        return ""

    @staticmethod
    def _handoff_ref(entry: dict[str, Any]) -> str:
        return f"RP-{entry.get('id')} {entry.get('操作步骤', '')}".strip()

    @staticmethod
    def _title(entry: dict[str, Any]) -> str:
        return str(entry.get("操作步骤", "") or f"实施记录{entry.get('id')}")
