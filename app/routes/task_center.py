"""统一经营任务中心。操作仍走带版本校验的调查接口。"""
from fastapi import APIRouter, Depends, Query

from app.auth.dependencies import get_current_user
from app.deps import get_db
from app.services.task_center import TaskFilter, attention_count, list_tasks

router = APIRouter(tags=["经营任务"])


@router.get("/api/business-tasks/attention")
def pending_count(user=Depends(get_current_user), db=Depends(get_db)):
    return {"attention": attention_count(db, user.username)}


@router.get("/api/business-tasks")
def tasks(status: TaskFilter = "all", store: str = Query("", max_length=100),
          q: str = Query("", max_length=128), page: int = Query(1, ge=1, le=1_000_000),
          page_size: int = Query(20, ge=1, le=100), user=Depends(get_current_user), db=Depends(get_db)):
    return list_tasks(db, user.username, status=status, store=store, q=q, page=page, page_size=page_size)
