"""工艺签核凭证领域服务。

签核权限的核心规则：凭证必须同时匹配
- 操作人（具体到操作者本人）
- 修复工艺（具体到某一项工艺，而非泛化资质）
- 经办时的指导资格（指导人在办理时点仍持有效指导资格）

补训更正会让原指导人失去同项工艺的下一次签核资格，对应凭证转为「已失效」，
但已经发出的初次施工签核原件不因返工而更换签发人（该留痕在修复实施记录中保护）。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


# 凭证有效状态；只有有效凭证才承载签核权限
CREDENTIAL_VALID_STATUS = "有效凭证"


class CraftCredentialService(BaseModuleService):
    MODULE = "craft_credential"
    ENTITY = "工艺签核凭证"
    OPERATION_TERM = "签发凭证"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "凭证编号", "操作人", "修复工艺", "指导人", "指导资格",
        "资格依据", "签发日期", "失效日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["凭证编号", "操作人", "修复工艺", "指导人"]
    STATUS_ORDER = ["待签发", "有效凭证", "已失效"]
    ACTION_RULES = {
        "签发凭证": "有效凭证",
        "补训更正": "已失效",
        "恢复资格": "有效凭证",
    }
    NEGATIVE_ACTIONS = ["补训更正"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is not None and not entry.get("指导资格"):
            # 新登记待签发凭证先挂「待生效」，签发动作后转为「有效」
            entry["指导资格"] = "待生效"
        return entry, missing

    def _run_action(
        self,
        entry_id: int,
        action: str,
        actor: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super()._run_action(entry_id, action, actor=actor, extra=extra)
        if entry is None:
            return None, message
        # 指导资格随凭证状态同步，保证「经办时的指导资格」可直接核验
        if action == "签发凭证":
            entry["指导资格"] = "有效"
        elif action == "补训更正":
            entry["指导资格"] = "已失效"
            entry["备注说明"] = (
                f"{entry.get('备注说明') or ''}"
                f"｜补训更正：指导人{entry.get('指导人')}失去同项工艺下一次签核资格"
            ).strip("｜")
        elif action == "恢复资格":
            entry["指导资格"] = "有效"
        return entry, message


def find_valid_credential(operator: str, craft: str, instructor: str) -> dict[str, Any] | None:
    """三维匹配签核权限：操作人 + 具体工艺 + 经办时指导资格同时命中才算有效。

    供修复实施在保存返工结工前核验，未取得有效工艺凭证的人将被阻止越权完工。
    """
    operator = (operator or "").strip()
    craft = (craft or "").strip()
    instructor = (instructor or "").strip()
    for row in store.rows("craft_credential"):
        if row.get("status") != CREDENTIAL_VALID_STATUS:
            continue
        if row.get("指导资格") != "有效":
            continue
        if (str(row.get("操作人", "")).strip() == operator
                and str(row.get("修复工艺", "")).strip() == craft
                and str(row.get("指导人", "")).strip() == instructor):
            return row
    return None


def eligible_instructors(operator: str, craft: str) -> list[dict[str, Any]]:
    """返回某操作人在某项工艺下，当前仍持有效指导资格的全部指导人凭证。"""
    operator = (operator or "").strip()
    craft = (craft or "").strip()
    result: list[dict[str, Any]] = []
    for row in store.rows("craft_credential"):
        if row.get("status") != CREDENTIAL_VALID_STATUS or row.get("指导资格") != "有效":
            continue
        if str(row.get("操作人", "")).strip() == operator and str(row.get("修复工艺", "")).strip() == craft:
            result.append(row)
    return result
