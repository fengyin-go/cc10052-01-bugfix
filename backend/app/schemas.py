"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    # 领域动作会携带批次回执、逐条判定等附加数据，列表/动作骨架保持兼容。
    extra: dict[str, Any] = Field(default_factory=dict)


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class BatchCheckPayload(BaseModel):
    """AA预检批量提交：操作员多选待检验记录一次提交，可带批次号幂等重试。"""

    entry_ids: list[int] = Field(default_factory=list)
    batch_no: str | None = None


class RerunPayload(BaseModel):
    """重跑预检：新轮次独立成一条记录，可覆盖新一轮P值分布。"""

    p_dist: str | None = None


class VoucherCheckPayload(BaseModel):
    """样本量核对入口必须带入服务端签发的样本核对凭证。"""

    voucher: str


class ReissuePayload(BaseModel):
    """登记回执丢失后的补办：凭凭证恢复原轮次待办。"""

    voucher: str


class RescanGroupPayload(BaseModel):
    """分组差异复扫：用当前有效分组比对核对时采用的分组快照。"""

    voucher: str


class ReviewPayload(BaseModel):
    """依据分组差异提出复核。"""

    diff_id: int
    remark: str | None = None
