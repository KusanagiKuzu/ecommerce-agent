"""自动化任务管理 API 路由（原版 electric 接口）。"""
from __future__ import annotations

from datetime import time as dt_time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.auth.dependencies import get_current_admin, get_current_user
from app.auth.schemas import UserInfo

router = APIRouter(prefix="/api/automation", tags=["自动化任务"])


class AutomationTaskUpdate(BaseModel):
    schedule_time: str | None = None
    enabled: bool | None = None
    config: dict | None = None


def _scheduler(request: Request):
    sched = getattr(request.app.state, "scheduler", None)
    if sched is None:
        raise HTTPException(status_code=503, detail="自动化调度器未启用")
    return sched


@router.get("/tasks")
def get_automation_tasks(
    request: Request, _: UserInfo = Depends(get_current_user)
) -> list[dict]:
    return _scheduler(request).get_all_tasks()


@router.get("/tasks/{task_id}")
def get_automation_task(
    task_id: str, request: Request, _: UserInfo = Depends(get_current_user)
) -> dict:
    task = _scheduler(request).get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task.to_dict()


@router.post("/tasks/{task_id}/enable")
def enable_automation_task(
    task_id: str, request: Request, _: UserInfo = Depends(get_current_admin)
) -> dict:
    sched = _scheduler(request)
    task = sched.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    sched.enable_task(task_id)
    return {"success": True, "message": f"任务 {task.name} 已启用"}


@router.post("/tasks/{task_id}/disable")
def disable_automation_task(
    task_id: str, request: Request, _: UserInfo = Depends(get_current_admin)
) -> dict:
    sched = _scheduler(request)
    task = sched.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    sched.disable_task(task_id)
    return {"success": True, "message": f"任务 {task.name} 已禁用"}


@router.post("/tasks/{task_id}/run")
async def run_automation_task(
    task_id: str, request: Request, _: UserInfo = Depends(get_current_admin)
) -> dict:
    sched = _scheduler(request)
    if not sched.get_task(task_id):
        raise HTTPException(status_code=404, detail="任务不存在")
    return await sched.trigger_task(task_id)


@router.patch("/tasks/{task_id}")
def update_automation_task(
    task_id: str,
    payload: AutomationTaskUpdate,
    request: Request,
    _: UserInfo = Depends(get_current_admin),
) -> dict:
    sched = _scheduler(request)
    task = sched.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    if payload.schedule_time is not None:
        try:
            hour, minute = map(int, payload.schedule_time.split(":"))
            task.schedule_time = dt_time(hour, minute)
            sched._update_next_run(task)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="时间格式须为 HH:MM") from exc

    if payload.enabled is not None:
        if payload.enabled:
            sched.enable_task(task_id)
        else:
            sched.disable_task(task_id)

    if payload.config is not None:
        task.config = payload.config

    return {"success": True, "task": task.to_dict()}
