"""统一经营任务中心。操作仍走带版本校验的调查接口。"""
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, Path, Query

from app.auth.dependencies import get_current_user
from app.deps import get_db
from app.services.business_reports import list_reports, mark_read
from app.services.interventions import list_interventions
from app.services.task_center import TaskFilter, attention_count, list_tasks

router = APIRouter(tags=["经营任务"])


@router.get("/api/business-interventions")
def interventions(page: int = Query(1, ge=1, le=1_000_000), page_size: int = Query(20, ge=1, le=100),
                  user=Depends(get_current_user), db=Depends(get_db)):
    return list_interventions(db, user.username, page=page, page_size=page_size)


@router.get("/api/business-tasks/attention")
def pending_count(user=Depends(get_current_user), db=Depends(get_db)):
    return {"attention": attention_count(db, user.username)}


@router.get("/api/business-tasks/jd")
def jd_tasks(user=Depends(get_current_user), db=Depends(get_db)):
    from app.services.order_investigations import trial_tasks
    return trial_tasks(db, user.username)


class ExperienceEdit(BaseModel):
    version: int = Field(ge=1)
    revision: int = Field(ge=1)
    note: str = Field(min_length=1, max_length=240)


@router.get("/api/business-tasks/jd/experience")
def experience(user=Depends(get_current_user), db=Depends(get_db)):
    from app.services.jd_experience import entries
    return [item for item, _ in entries(db, user.username)]


@router.put("/api/business-tasks/jd/experience/{case_id}")
def correct_experience(body: ExperienceEdit, case_id: int = Path(ge=1, le=2147483647),
                       user=Depends(get_current_user), db=Depends(get_db)):
    from app.services.jd_experience import change
    return change(db, user.username, case_id, body.version, body.revision, body.note)


@router.delete("/api/business-tasks/jd/experience/{case_id}")
def withdraw_experience(case_id: int = Path(ge=1, le=2147483647), version: int = Query(ge=1),
                        revision: int = Query(ge=1), user=Depends(get_current_user), db=Depends(get_db)):
    from app.services.jd_experience import change
    return change(db, user.username, case_id, version, revision, None)


@router.get("/api/business-tasks")
def tasks(status: TaskFilter = "all", store: str = Query("", max_length=100),
          q: str = Query("", max_length=128), page: int = Query(1, ge=1, le=1_000_000),
          page_size: int = Query(20, ge=1, le=100), user=Depends(get_current_user), db=Depends(get_db)):
    return list_tasks(db, user.username, status=status, store=store, q=q, page=page, page_size=page_size)


@router.get("/api/business-reports")
def reports(unread_only: bool = False, page: int = Query(1, ge=1, le=1_000_000),
            page_size: int = Query(20, ge=1, le=100), user=Depends(get_current_user), db=Depends(get_db)):
    return list_reports(db, user.username, unread_only=unread_only, page=page, page_size=page_size)


@router.post("/api/business-reports/{plan_id}/{version}/read")
def acknowledge(plan_id: int = Path(ge=1, le=2_147_483_647), version: int = Path(ge=1, le=2_147_483_647),
                user=Depends(get_current_user), db=Depends(get_db)):
    return mark_read(db, user.username, plan_id, version)
