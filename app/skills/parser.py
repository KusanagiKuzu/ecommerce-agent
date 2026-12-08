"""Parse documents as data. Never follow references or execute resources."""
import re

import yaml
from yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent

from app.agents.tools import LOCAL_TOOLS
from app.skills.schemas import SkillDefinition


class _Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = [key.value for key, _ in node.value]
        if any(not isinstance(key, str) for key in keys) or len(keys) != len(set(keys)):
            raise ValueError("元数据字段无效或重复")
        return super().construct_mapping(node, deep)


def parse(text: str) -> tuple[dict, list[str]]:
    if len(text.encode("utf-8")) > 65536 or "\x00" in text:
        raise ValueError("请使用不超过 64 KiB 的 UTF-8 Markdown 文件")
    body = text.lstrip("\ufeff").replace("\r\n", "\n").strip()
    meta = {}
    warnings = []
    if body.startswith("---\n"):
        parts = re.split(r"(?m)^---[ \t]*$", body[4:], maxsplit=1)
        if len(parts) != 2:
            raise ValueError("YAML 头部缺少结束分隔符")
        header, body = parts
        try:
            depth = 0
            for event in yaml.parse(header, Loader=_Loader):
                depth += int(isinstance(event, CollectionStartEvent)) - int(isinstance(event, CollectionEndEvent))
                if depth > 6 or isinstance(event, AliasEvent) or getattr(event, "anchor", None):
                    raise ValueError("不支持 YAML 锚点、别名或过深嵌套")
            meta = yaml.load(header, Loader=_Loader)
        except (yaml.YAMLError, OverflowError, TypeError) as exc:
            raise ValueError("YAML 元数据格式有误") from exc
        if not isinstance(meta, dict) or not all(isinstance(k, str) for k in meta):
            raise ValueError("YAML 头部必须是键值对象")
    else:
        warnings.append("未发现 YAML 头部，请补充技能标识、角色和描述。")
    if not body.strip():
        raise ValueError("请填写技能正文")
    if meta.keys() - SkillDefinition.model_fields.keys():
        warnings.append("不支持的扩展字段已忽略。")
    if re.search(r"(?:scripts|references|assets)/|https?://|```", body):
        warnings.append("仅导入文本，不加载链接、附属文件或执行脚本。")
    data = {k: v for k, v in meta.items() if k in SkillDefinition.model_fields}
    data["instructions"] = body.strip()
    data.setdefault("display_name", data.get("name", ""))
    data.setdefault("role", data["display_name"])
    if isinstance(data.get("version"), (float, int)) and not isinstance(data["version"], bool):
        data["version"] = str(data["version"])
    data.setdefault("version", "1.0")
    for field in ("tools", "triggers", "examples"):
        values = data.get(field, [])
        if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
            raise ValueError(f"{field} 必须是文本列表")
    if "auto_select" in data and not isinstance(data["auto_select"], bool):
        raise ValueError("auto_select 必须是布尔值")
    if any(not isinstance(v, str) for k, v in data.items() if k not in ("tools", "triggers", "examples", "auto_select")):
        raise ValueError("角色、描述和名称等字段必须为文本")
    for tool in data.get("tools", []):
        if tool not in LOCAL_TOOLS:
            warnings.append(f"未授权工具已排除：{tool[:100]}")
    data["tools"] = [t for t in data.get("tools", []) if t in LOCAL_TOOLS]
    return data, warnings


def export_markdown(definition: SkillDefinition) -> str:
    fields = definition.model_dump(exclude={"instructions"})
    header = yaml.safe_dump(fields, sort_keys=False, allow_unicode=True)
    return f"---\n{header}---\n\n{definition.instructions}\n"
