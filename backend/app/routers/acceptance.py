"""词库验收报告接口：导入交换包、按范围试算/验收/上架、核对可用范围。

这些路由必须先于通用 /api/{module}/{entry_id} 注册，否则路径会被动态路由吃掉。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services import service_for

router = APIRouter(prefix="/api/word_acceptance", tags=["词库验收"])


class PackPayload(BaseModel):
    词包名称: str
    词包版本: str
    来源: str
    明细: list[dict[str, Any]] = Field(default_factory=list)
    负责人: str = "系统"
    备注说明: str = ""


class ScopePayload(BaseModel):
    范围: str
    样本: list[str] | str | None = None
    操作人: str | None = None


def _service():
    return service_for("word_acceptance")


def _require(entry_id: int):
    entry = _service().get_entry(entry_id)
    if entry is None:
        raise HTTPException(404, f"验收报告 {entry_id} 不存在")
    return entry


@router.post("/packs", response_model=ActionResult)
def import_pack(payload: PackPayload) -> ActionResult:
    service = _service()
    entry, message = service.register_pack(
        name=payload.词包名称,
        version=payload.词包版本,
        source=payload.来源,
        rows=payload.明细,
        operator=payload.负责人,
        remark=payload.备注说明,
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/{entry_id}/scopes")
def list_scopes(entry_id: int) -> dict[str, Any]:
    _require(entry_id)
    return _service().check_scopes(entry_id, persist=False)


@router.post("/{entry_id}/trial", response_model=ActionResult)
def trial(entry_id: int, payload: ScopePayload) -> ActionResult:
    _require(entry_id)
    entry, message = _service().trial_scope(entry_id, payload.范围, payload.样本)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/{entry_id}/accept", response_model=ActionResult)
def accept(entry_id: int, payload: ScopePayload) -> ActionResult:
    _require(entry_id)
    entry, message = _service().accept_scope(
        entry_id, payload.范围, payload.操作人 or "主管")
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/{entry_id}/publish", response_model=ActionResult)
def publish(entry_id: int, payload: ScopePayload) -> ActionResult:
    _require(entry_id)
    entry, message = _service().publish_scope(entry_id, payload.范围)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/{entry_id}/cancel", response_model=ActionResult)
def cancel(entry_id: int, payload: ScopePayload) -> ActionResult:
    _require(entry_id)
    entry, message = _service().cancel(entry_id, payload.范围)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/{entry_id}/restore", response_model=ActionResult)
def restore(entry_id: int) -> ActionResult:
    _require(entry_id)
    entry, message = _service().restore(entry_id)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/{entry_id}/duplicate", response_model=ActionResult)
def duplicate(entry_id: int) -> ActionResult:
    _require(entry_id)
    entry, message = _service().duplicate_upload(entry_id)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/{entry_id}/check", response_model=ActionResult)
def check(entry_id: int) -> ActionResult:
    _require(entry_id)
    entry = _service().get_entry(entry_id)
    result = _service().check_scopes(entry_id, persist=True)
    lines = [
        f"{scope}范围：{result[scope]['说明']}"
        for scope in ("退款", "到账")
        if scope in result
    ]
    return ActionResult(ok=True, message="；".join(lines), entry=entry)
