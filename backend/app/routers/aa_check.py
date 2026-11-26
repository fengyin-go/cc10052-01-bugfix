"""AA预检器专用路由：批量检验、批次回执恢复、重跑与样本核对触发。

放在通用资源路由之前注册，使 /api/aa_check/... 的领域动作优先于
/api/{module}/{entry_id} 动态路径被匹配。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas import (
    ActionResult,
    BatchCheckPayload,
    RerunPayload,
)
from app.services import service_for
from app.services.aa_check import AaCheckService

router = APIRouter(prefix="/api/aa_check", tags=["AA预检器"])


def _service() -> AaCheckService:
    service = service_for("aa_check")
    assert isinstance(service, AaCheckService)
    return service


@router.post("/batch-runs", response_model=ActionResult)
def submit_batch(payload: BatchCheckPayload) -> ActionResult:
    """多选待检验记录一次提交；带 batch_no 重试时幂等恢复原批次。"""
    service = _service()
    data = service.batch_run_pending(
        entry_ids=payload.entry_ids or None,
        batch_no=(payload.batch_no or None),
    )
    return ActionResult(
        ok=bool(data.get("ok")),
        message=str(data.get("message", "")),
        extra=data.get("extra", {}),
    )


@router.get("/batch-runs", response_model=dict)
def list_batch_runs() -> dict:
    """列出批量作业回执，支持从原批次恢复查看。"""
    return {"items": _service().list_batch_jobs()}


@router.get("/batch-runs/{batch_no}", response_model=ActionResult)
def get_batch_run(batch_no: str) -> ActionResult:
    """恢复某批次的选中记录与逐条回执对应关系。"""
    job = _service().get_batch_job(batch_no)
    if job is None:
        return ActionResult(ok=False, message=f"批次 {batch_no} 不存在或已过期")
    return ActionResult(ok=True, message=str(job.get("message", "")), extra=job.get("extra", {}))


@router.post("/{entry_id}/rerun", response_model=ActionResult)
def rerun(entry_id: int, payload: RerunPayload) -> ActionResult:
    """重跑预检：独立登记新一轮记录，原轮次结论与凭证保留。"""
    data = _service().rerun_check(entry_id, p_dist=payload.p_dist)
    return ActionResult(
        ok=bool(data.get("ok")),
        message=str(data.get("message", "")),
        extra=data.get("extra", {}),
    )


@router.post("/produce-sample-ratio/{exp_code}", response_model=ActionResult)
def produce_sample_ratio(exp_code: str) -> ActionResult:
    """AA通过后触发样本量核对；同一次结果只允许生成一次。"""
    data = _service().produce_to_sample_ratio(exp_code)
    return ActionResult(
        ok=bool(data.get("ok")),
        message=str(data.get("message", "")),
        extra=data.get("extra", {}),
    )
