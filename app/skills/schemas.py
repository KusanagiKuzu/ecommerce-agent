from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class SkillDefinition(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=64)
    display_name: Short
    description: str = Field(min_length=1, max_length=600)
    role: Short
    instructions: str = Field(min_length=1, max_length=16000)
    category: Short = "自定义"
    tools: list[Short] = Field(default_factory=list, max_length=24)
    triggers: list[Short] = Field(default_factory=list, max_length=16)
    examples: list[Short] = Field(default_factory=list, max_length=8)
    version: Short = "1.0"
    auto_select: bool = False

    @field_validator("triggers", "tools", "examples")
    @classmethod
    def unique_items(cls, values):
        return list(dict.fromkeys(values))

    @field_validator("*", mode="before")
    @classmethod
    def reject_null_bytes(cls, value):
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str) and "\x00" in item:
                raise ValueError("技能内容含无效字符")
        return value


class SaveSkill(BaseModel):
    definition: SkillDefinition
    origin: Literal["personal", "imported"] = "personal"
    revision: int | None = Field(default=None, ge=1)


class Preferences(BaseModel):
    enabled: bool
    auto_select: bool


class Preview(BaseModel):
    markdown: str = Field(min_length=1, max_length=65536)


class Match(BaseModel):
    message: str = Field(min_length=1, max_length=5000)
