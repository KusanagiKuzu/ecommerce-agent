"""RAG 文本切块工具（原版 electric 逻辑）。"""
from __future__ import annotations

import re


def split_text(text: str, chunk_size: int = 600, chunk_overlap: int = 80) -> list[str]:
    """按固定字符数切块，并保留相邻块重叠内容。"""
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    if chunk_overlap < 0:
        raise ValueError("chunk_overlap 不能小于 0")
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap 必须小于 chunk_size")

    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    chunks: list[str] = []
    step = chunk_size - chunk_overlap
    start = 0

    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start += step

    return chunks


def split_markdown_by_headings(text: str, *, doc_title: str = "", max_chunk_size: int = 700,
                               chunk_overlap: int = 80) -> list[str]:
    if max_chunk_size <= 0 or chunk_overlap < 0:
        raise ValueError("切块参数无效")
    text = text.replace("\r\n", "\n").strip()
    title = re.match(r"^# +([^\n]+)", text)
    if title:
        doc_title = doc_title or title[1].strip()
        text = text[title.end():].strip()
    sections = [""] + re.split(r"(?m)^## +([^\n]+)", text)
    chunks = []
    for heading, body in zip(sections[::2], sections[1::2]):
        if not body.strip():
            continue
        label = " · ".join(filter(None, (doc_title, heading.strip())))
        prefix = f"[{label}]\n" if label else ""
        size = max_chunk_size - len(prefix)
        if size < 1:
            raise ValueError("标题超出片段长度")
        pending = ""
        for paragraph in re.split(r"\n\s*\n", body.strip()):
            combined = f"{pending}\n\n{paragraph}" if pending else paragraph
            if len(combined) <= size:
                pending = combined
                continue
            if pending:
                chunks.append(prefix + pending)
            parts = split_text(paragraph, size, min(chunk_overlap, size // 2))
            chunks.extend(prefix + part for part in parts[:-1])
            pending = parts[-1]
        if pending:
            chunks.append(prefix + pending)
    return chunks
