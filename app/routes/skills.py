from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select

from app.agents.tools import LOCAL_TOOLS
from app.auth.dependencies import get_current_user
from app.db.models import SkillPreference, SkillRevision
from app.deps import get_db
from app.skills.parser import export_markdown, parse
from app.skills.registry import Registry, commit, definition
from app.skills.creator import CreationRequest, draft
from app.skills.runtime import match
from app.skills.schemas import Match, Preferences, Preview, SaveSkill

router = APIRouter(prefix="/api/skills", tags=["助手技能"])


def registry(db=Depends(get_db), user=Depends(get_current_user)):
    return Registry(db, user.username)


Store = Annotated[Registry, Depends(registry)]


@router.get("")
def catalog(store: Store):
    return store.catalog()


@router.get("/tools")
def tools(store: Store):
    return LOCAL_TOOLS


@router.post("/import/preview")
def preview(body: Preview, store: Store):
    try:
        draft, warnings = parse(body.markdown)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    draft["auto_select"] = False
    return {"draft": draft, "warnings": warnings}


@router.post("", status_code=201)
def create(body: SaveSkill, store: Store):
    return store.save(body)


@router.post("/match")
def match_preview(body: Match, store: Store):
    return {"skill": match(body.message, store.catalog())}


@router.post("/generate")
def generate(body: CreationRequest, request: Request, store: Store):
    # Release the read transaction held by authentication before waiting on a model.
    store.db.rollback()
    return draft(request.app.state.llm, body.brief)


@router.get("/{key}")
def detail(key: str, store: Store):
    return store.get(key)


@router.put("/{key}")
def update(key: str, body: SaveSkill, store: Store):
    return store.save(body, key)


@router.delete("/{key}", status_code=204)
def remove(key: str, revision: int, store: Store):
    store.remove(key, revision)


@router.get("/{key}/export")
def export(key: str, store: Store):
    skill = definition(store.get(key))
    return Response(export_markdown(skill), media_type="text/markdown",
                    headers={"Content-Disposition": f'attachment; filename="{skill.name}.md"'})


@router.patch("/{key}/preferences")
def preferences(key: str, body: Preferences, store: Store):
    store.get(key)
    store.db.merge(SkillPreference(owner=store.owner, skill_id=key, **body.model_dump()))
    commit(store.db)
    return store.get(key)


@router.get("/{key}/versions")
def versions(key: str, store: Store):
    store.personal(key)
    rows = store.db.scalars(select(SkillRevision).where(SkillRevision.skill_id == key)
                            .order_by(SkillRevision.revision.desc()).limit(50))
    return [{"revision": r.revision, "created_at": r.created_at, "definition": r.definition} for r in rows]
