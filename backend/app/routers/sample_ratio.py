"""样本量核对专用路由：凭证驱动办理、回执补办、快照回查与分组差异复核。"""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas import (
    ActionResult,
    ReissuePayload,
    RescanGroupPayload,
    ReviewPayload,
    VoucherCheckPayload,
)
from app.services import service_for
from app.services.sample_ratio import SampleRatioService

router = APIRouter(prefix="/api/sample_ratio", tags=["样本量核对"])


def _service() -> SampleRatioService:
    service = service_for("sample_ratio")
    assert isinstance(service, SampleRatioService)
    return service


@router.post("/voucher-check", response_model=ActionResult)
def voucher_check(payload: VoucherCheckPayload) -> ActionResult:
    """带入样本核对凭证办理：服务端据此确定资格与实际采用的样本。"""
    data = _service().run_check_by_voucher(payload.voucher)
    return ActionResult(
        ok=bool(data.get("ok")),
        message=str(data.get("message", "")),
        extra=data.get("extra", {}),
    )


@router.post("/reissue", response_model=ActionResult)
def reissue(payload: ReissuePayload) -> ActionResult:
    """登记回执丢失时补办原轮次待办，不新建重复批次。"""
    data = _service().reissue_todo(payload.voucher)
    return ActionResult(
        ok=bool(data.get("ok")),
        message=str(data.get("message", "")),
        extra=data.get("extra", {}),
    )


@router.get("/snapshot/{voucher}", response_model=ActionResult)
def snapshot(voucher: str) -> ActionResult:
    """回查该次核对实际采用的预检与分组数据。"""
    data = _service().get_adopted_snapshot(voucher)
    return ActionResult(
        ok=bool(data.get("ok")),
        message=str(data.get("message", "")),
        extra=data.get("extra", {}),
    )


@router.post("/group-diff/rescan", response_model=ActionResult)
def rescan_group_diff(payload: RescanGroupPayload) -> ActionResult:
    """复扫有效用户两轮之间的换组，逐人生成分组差异。"""
    data = _service().rescan_group_diff(payload.voucher)
    return ActionResult(
        ok=bool(data.get("ok")),
        message=str(data.get("message", "")),
        extra=data.get("extra", {}),
    )


@router.post("/group-diff/review", response_model=ActionResult)
def raise_review(payload: ReviewPayload) -> ActionResult:
    """依据分组差异提出复核。"""
    data = _service().raise_review(payload.diff_id, remark=payload.remark)
    return ActionResult(
        ok=bool(data.get("ok")),
        message=str(data.get("message", "")),
        extra=data.get("extra", {}),
    )
