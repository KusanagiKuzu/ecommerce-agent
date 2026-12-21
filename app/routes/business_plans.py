from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from app.auth.dependencies import get_current_user
from app.deps import get_db
from app.services import business_plans as plans

router = APIRouter(prefix="/api/investigations/{case_id}/plan", tags=["调查计划"])


class Goal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str = Field(min_length=1, max_length=300)
    days: int = Field(strict=True, ge=1, le=30)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(strict=True, gt=0)
    action: Literal["approve", "renew", "deny", "pause", "resume", "cancel", "retry"]


class Revision(Goal):
    version: int = Field(strict=True, gt=0)


class ScopeSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(strict=True, gt=0)
    candidate_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class Extension(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(strict=True, gt=0)
    days: int = Field(strict=True, ge=2, le=30)


@router.post("/select")
def select_scope(case_id: int, body: ScopeSelection, user=Depends(get_current_user), db=Depends(get_db)):
    return plans.select_scope(db, user.username, case_id, body.version, body.candidate_id)


@router.post("/extend")
def extend(case_id: int, body: Extension, user=Depends(get_current_user), db=Depends(get_db)):
    return plans.extend(db, user.username, case_id, body.version, body.days)


@router.post("/revise")
def revise(case_id: int, body: Revision, user=Depends(get_current_user), db=Depends(get_db)):
    return plans.revise(db, user.username, case_id, body.version, body.goal, body.days)


@router.get("")
def get_plan(case_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    return plans.read(db, user.username, case_id)


@router.post("")
def start(case_id: int, body: Goal, user=Depends(get_current_user), db=Depends(get_db)):
    return plans.propose(db, user.username, case_id, body.goal, body.days, plans.DEFAULT_STEPS)


@router.post("/action")
def decide(case_id: int, body: Decision, user=Depends(get_current_user), db=Depends(get_db)):
    return plans.change(db, user.username, case_id, body.version, body.action)
