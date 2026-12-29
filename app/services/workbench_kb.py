"""内置知识同步和工作台对话检索。"""
from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import delete, select

from app.db.models import KnowledgeChunk, KnowledgeDocument
from app.db.session import dialect_insert
from app.rag.rag_engine import scoped_digest
from app.rag.text_splitter import split_markdown_by_headings

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "data" / "knowledge"


def sync_builtin_knowledge(engine, db):
    for namespace in ("system", "domain"):
        for path in sorted((KNOWLEDGE_DIR / namespace).glob("*.md")):
            key = f"{namespace}/{path.name}"
            data = path.read_bytes()
            digest = scoped_digest(namespace, "", data)
            lookup = select(KnowledgeDocument).where(
                KnowledgeDocument.namespace == namespace,
                KnowledgeDocument.owner_id == "",
                KnowledgeDocument.source_key == key,
            )
            row = db.scalar(lookup)
            changed = row is None or row.digest != digest
            store = engine.vector_store
            if not changed:
                if store is None:
                    continue
                if row.index_status == "indexed" and row.embedding_model == engine.model_id:
                    try:
                        if not hasattr(store, "has_document") or store.has_document(row.id, row.chunk_count):
                            continue
                    except Exception:
                        engine.index_error = "无法核对向量索引"
                        continue
            text = data.decode("utf-8-sig")
            title = text.splitlines()[0].removeprefix("# ").strip()[:250]
            chunks = split_markdown_by_headings(text, doc_title=title)
            if not chunks:
                continue
            replacing = row is not None and changed
            if row is None:
                db.execute(dialect_insert(db, KnowledgeDocument).values(
                    name=title + ".md", digest=digest, namespace=namespace, owner_id="",
                    source_key=key, readonly=True, file_type="md",
                ).on_conflict_do_nothing(index_elements=["digest"]))
                row = db.scalar(lookup)
                if row is None:
                    continue
            if changed:
                row.digest = digest
                row.name = title + ".md"
                row.chunk_count = len(chunks)
                row.vector_indexed = False
                row.index_status = "pending"
                db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == row.id))
                db.add_all(KnowledgeChunk(document_id=row.id, position=i, content=chunk)
                           for i, chunk in enumerate(chunks, 1))
                db.commit()
            engine.index_document(db, row, chunks, replace=replacing)


_BEGINNER = re.compile(r"怎么用|咋用|不会用|新手|啥是方案|什么是方案|怎么生成方案|对话模式|方案模式")


def route_knowledge_namespaces(message: str, chat_mode: str) -> list[str]:
    text = re.sub(r"[\W_]+", "", message.lower())
    if not text or re.fullmatch(
        r"(?:你好呀?|您好|嗨|哈喽|在吗|在不在|谢谢你?|多谢|好的?|好哒|嗯+|收到|明白了|再见|早上好|晚安|hi|hello|ok|thanks)+",
        text,
    ):
        return []
    if _BEGINNER.search(text):
        return ["system"]
    if chat_mode == "plan":
        return ["system", "domain", "user"]
    planning = re.search(r"模块|编排|规划|计划|方案|工作台", text)
    limits = re.search(
        r"积分|额度|收费|计费|缓存|扣费|搜索量|口径|怎么算|如何计算|支持|覆盖|限制|权限|数据源|数据来源|为什么没有|有无|有没有|能否|能不能",
        text,
    )
    business = re.search(
        r"诊断|定价|价格带|客单|转化|毛利|利润|销量|销售额|下滑|差评|评价|评论|退货|选品|新品|开发|上新|款式|女装|尺码|版型|主图|面料|竞品|运营|复盘|sop|cvr|aov|知识库|上传|文档",
        text,
    )
    if business and not limits and not re.search(r"抖音.*(?:评论|评价)", text):
        return ["domain", "user"] + (["system"] if planning else [])
    if planning or limits or re.search(
        r"aura|功能|用法|怎么用|怎么操作|全店|跨市场|平台|买家评价|买家评论|抖音|天猫|京东|热销榜|指标|依赖|取数|kleardata|改价|下单|能做|markettrend|marketinsight|productdesign",
        text,
    ):
        return ["system"]
    return ["domain", "user"]


def retrieve_workbench_knowledge(engine, db, message: str, *, chat_mode: str,
                                 owner_id: str, top_k: int = 3) -> dict:
    scopes = route_knowledge_namespaces(message, chat_mode)
    result = {"namespaces": scopes, "hits": [], "context_text": ""}
    if not scopes or engine is None or top_k <= 0:
        return result
    aliases = {"cvr": "转化率", "aov": "客单价", "kleardata": "外部查询积分",
               "market_insight": "市场解析与评价", "product_design": "新品设计与开发方案",
               "market_trend": "跨市场热度与搜索量", "product_list": "热销商品列表分析"}
    query = re.sub(r"[a-zA-Z_]+", lambda m: aliases.get(m[0].lower(), m[0]), message)
    # 口语短句在纯关键词检索下可能与章节没有重合字词。
    if scopes == ["system"] and _BEGINNER.search(message):
        query += " 什么是方案，对话模式和方案模式的区别" if "方案" in message or "模式" in message else " 新手怎么快速上手工作台"
    hits = engine.search(query, db=db, namespaces=tuple(scopes), owner_id=owner_id, top_k=top_k)
    labels = {"system": "使用说明", "domain": "经营方法", "user": "你的资料"}
    parts = []
    for hit in hits[:top_k]:
        content = (hit.get("content") or hit.get("text") or "").strip()
        if not content or hit.get("score", 0) < 0.32:
            continue
        label = labels[hit.get("namespace", "user")]
        source = " ".join((hit.get("source") or hit.get("name") or "").split())
        result["hits"].append(hit)
        parts.append(f"【{label} · {source}】\n{content}")
    result["context_text"] = "\n\n".join(parts)
    return result


def search_workbench_knowledge_direct(
    engine,
    db,
    *,
    query: str,
    scope: str = "all",
    owner_id: str = "",
    top_k: int = 3,
) -> list[dict]:
    """供 Agentic RAG 工具按模型改写后的精准查询词和指定知识域直接检索。"""
    cleaned = (query or "").strip()
    if not cleaned or engine is None or db is None or top_k <= 0:
        return []
    scope_map = {
        "system": ("system",),
        "domain": ("domain",),
        "user": ("user",),
        "all": ("system", "domain", "user"),
    }
    scopes = scope_map.get(scope, ("system", "domain", "user"))
    aliases = {
        "cvr": "转化率", "aov": "客单价", "kleardata": "外部查询积分",
        "market_insight": "市场解析与评价", "product_design": "新品设计与开发方案",
        "market_trend": "跨市场热度与搜索量", "product_list": "热销商品列表分析",
    }
    normalized = re.sub(r"[a-zA-Z_]+", lambda m: aliases.get(m[0].lower(), m[0]), cleaned)
    raw_hits = engine.search(normalized, db=db, namespaces=scopes, owner_id=owner_id, top_k=top_k)
    return [
        {
            "namespace": hit.get("namespace", "user"),
            "source": " ".join((hit.get("source") or hit.get("name") or "").split()),
            "score": float(hit.get("score") or 0.0),
            "content": (hit.get("content") or hit.get("text") or "").strip(),
        }
        for hit in raw_hits[:top_k]
        if (hit.get("content") or hit.get("text") or "").strip() and float(hit.get("score") or 0.0) >= 0.32
    ]
