"""分组分配器专用路由：复查样本更正用户组别，支撑分组差异复扫与复核。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.schemas import ActionResult
from app.services import service_for
from app.services.variant_assign import VariantAssignService

router = APIRouter(prefix="/api/variant_assign", tags=["分组分配器"])


class ReassignPayload(BaseModel):
    new_group: str
    reason: str | None = None


def _service() -> VariantAssignService:
    service = service_for("variant_assign")
    assert isinstance(service, VariantAssignService)
    return service


@router.post("/{entry_id}/reassign", response_model=ActionResult)
def reassign(entry_id: int, payload: ReassignPayload) -> ActionResult:
    """用仍有效的复查样本更正一人的组别，保留变更历史供差异复核。"""
    data: dict[str, Any] = _service().reassign_user(entry_id, payload.new_group)
    if not data.get("ok"):
        return ActionResult(ok=False, message=str(data.get("message", "更正失败")))
    return ActionResult(
        ok=True,
        message=str(data.get("message", "组别已更正")),
        extra={"reason": payload.reason or ""},
    )
