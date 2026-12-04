"""签核交接单领域服务。

承载返工/复验全过程的凭据留痕：返工领取单、复验等候单、迟到凭据、检验包、开始办理凭据等。
关键约束：任何改派都只新增单据、不删除旧单据，因此之前的开始办理凭据始终可以查回。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class SignoffHandoffService(BaseModuleService):
    MODULE = "signoff_handoff"
    ENTITY = "签核交接单"
    OPERATION_TERM = "登记凭据"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "单据编号", "单据类型", "关联实施", "经办人", "指导人",
        "凭据说明", "办理日期", "来源单据", "备注说明",
    ]
    REQUIRED_FIELDS = ["单据编号", "单据类型", "关联实施", "经办人"]
    STATUS_ORDER = ["待登记", "已登记", "已受理", "已领取", "在途中", "已归档"]
    ACTION_RULES = {
        "登记凭据": "已登记",
        "受理凭据": "已受理",
        "领取凭据": "已领取",
        "发出在途": "在途中",
        "归档备查": "已归档",
    }
    NEGATIVE_ACTIONS = []
