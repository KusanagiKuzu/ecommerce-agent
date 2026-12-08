from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.agents.tools import LOCAL_TOOLS
from app.db.models import SkillPreference, SkillRevision, UserSkill
from app.skills.parser import parse
from app.skills.schemas import SaveSkill, SkillDefinition


@lru_cache(maxsize=1)
def builtins() -> dict[str, SkillDefinition]:
    result = {}
    for path in sorted(Path(__file__).with_name("builtin").glob("*/SKILL.md")):
        data, warnings = parse(path.read_text(encoding="utf-8"))
        skill = SkillDefinition.model_validate(data)
        if skill.name != path.parent.name or warnings:
            raise ValueError(f"内置技能定义异常 {path}: {warnings}")
        result[f"builtin:{skill.name}"] = skill
    return result


def commit(db: Session):
    try:
        db.commit()
    except (IntegrityError, StaleDataError) as exc:
        db.rollback()
        raise HTTPException(409, "标识已存在或版本发生变化，请刷新后重试") from exc


class Registry:
    def __init__(self, db: Session, owner: str):
        self.db = db
        self.owner = owner

    def personal(self, key: str) -> UserSkill:
        row = self.db.scalar(select(UserSkill).where(UserSkill.owner == self.owner, UserSkill.id == key))
        if not row:
            raise HTTPException(404, "技能不存在或无权访问")
        return row

    @staticmethod
    def _view(key, definition, origin, revision, pref):
        return {
            **definition, "id": key, "origin": origin, "revision": revision,
            "enabled": pref.enabled if pref else True,
            "auto_select": pref.auto_select if pref else bool(definition["auto_select"]),
        }

    def get(self, key: str) -> dict:
        pref = self.db.get(SkillPreference, (self.owner, key))
        if key in builtins():
            return self._view(key, builtins()[key].model_dump(), "builtin", 1, pref)
        row = self.personal(key)
        return self._view(key, row.definition, row.origin, row.revision, pref)

    def catalog(self) -> list[dict]:
        prefs = {p.skill_id: p for p in self.db.scalars(
            select(SkillPreference).where(SkillPreference.owner == self.owner))}
        # JSON projection keeps role instructions out of discovery and matching.
        fields = [k for k in SkillDefinition.model_fields if k != "instructions"]
        stmt = select(
            UserSkill.id, UserSkill.origin, UserSkill.revision,
            *(UserSkill.definition[k].label(k) for k in fields),
        ).where(UserSkill.owner == self.owner).order_by(UserSkill.updated_at.desc())
        items = [
            self._view(row.id, {k: row[k] for k in fields}, row.origin, row.revision, prefs.get(row.id))
            for row in self.db.execute(stmt).mappings()
        ]
        items.extend(self._view(k, v.model_dump(exclude={"instructions"}), "builtin", 1, prefs.get(k))
                     for k, v in builtins().items())
        return items

    def save(self, body: SaveSkill, key: str | None = None):
        data = body.definition.model_dump()
        if set(data["tools"]) - LOCAL_TOOLS.keys():
            raise HTTPException(422, "含未授权工具，请从可用工具列表选择")
        if key is None:
            if body.origin == "imported":
                data["auto_select"] = False
            row = UserSkill(id=str(uuid4()), owner=self.owner, origin=body.origin)
            self.db.add(row)
        else:
            row = self.personal(key)
            if row.revision != body.revision:
                raise HTTPException(409, "技能版本已更新，请刷新后重试")
            pref = self.db.get(SkillPreference, (self.owner, key))
            if pref:
                pref.auto_select = data["auto_select"]
            if row.definition == data:
                commit(self.db)
                return self.get(key)
            self.db.add(SkillRevision(skill_id=key, revision=row.revision, definition=row.definition))
        row.name = data["name"]
        row.definition = data
        commit(self.db)
        return self.get(row.id)

    def remove(self, key: str, revision: int):
        row = self.personal(key)
        if row.revision != revision:
            raise HTTPException(409, "技能版本已更新，请刷新后重试")
        pref = self.db.get(SkillPreference, (self.owner, key))
        if pref:
            self.db.delete(pref)
        self.db.delete(row)
        commit(self.db)


def definition(item: dict) -> SkillDefinition:
    return SkillDefinition.model_validate({k: item[k] for k in SkillDefinition.model_fields})
