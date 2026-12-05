"""RAG 多格式文档加载器 —— 融合原版 PDF/TXT/MD 加载器与 DOCX/CSV/XLSX 结构化提取。"""
from __future__ import annotations

import csv
import logging
import re
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from pypdf import PdfReader

from app.importers.tabular import check_zip, decode_text, tabular_sheets
from app.rag.config import ALLOWED_EXTENSIONS, CHUNK_OVERLAP, CHUNK_SIZE
from app.rag.text_splitter import split_text

logger = logging.getLogger(__name__)

MAX_CHARACTERS = 400_000
NAMESPACE = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def _sections(name: str, data: bytes):
    extension = Path(name).suffix.lower()
    if extension in {".txt", ".md"}:
        yield decode_text(data)
    elif extension == ".docx":
        check_zip(data)
        with ZipFile(BytesIO(data)) as archive:
            doc = ElementTree.fromstring(archive.read("word/document.xml"))
            for paragraph in doc.findall(".//w:p", NAMESPACE):
                yield "".join(
                    node.text or "" for node in paragraph.findall(".//w:t", NAMESPACE)
                )
    elif extension == ".pdf":
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or len(reader.pages) > 300:
            raise ValueError("请上传 300 页以内且未加密的 PDF")
        for idx, page in enumerate(reader.pages, 1):
            value = (page.extract_text() or "").strip()
            if value:
                yield f"第 {idx} 页\n{value}"
    elif extension in {".csv", ".xlsx"}:
        csv.field_size_limit(MAX_CHARACTERS)
        for sheet, rows in tabular_sheets(name, data):
            yield f"工作表 {sheet}"
            header = next(rows, ())
            yield " | ".join(str(value or "") for value in header)
            for row in rows:
                if any(value is not None and value != "" for value in row):
                    yield " | ".join(
                        f"{header[i]}={value}"
                        if i < len(header) and header[i]
                        else str(value)
                        for i, value in enumerate(row)
                        if value is not None and value != ""
                    )
    else:
        raise ValueError("支持 TXT、MD、DOCX、PDF、CSV 和 XLSX")


def extract_text(name: str, data: bytes) -> str:
    """从文档字节流提取清洗后的纯文本。"""
    sections: list[str] = []
    length = 0
    for raw in _sections(name, data):
        paragraph = re.sub(r"[ \t]+", " ", raw).strip()
        if paragraph:
            length += len(paragraph) + 1
            if length > MAX_CHARACTERS:
                raise ValueError("提取的文档文字超过 40 万字")
            sections.append(paragraph)
    content = "\n".join(sections).strip()
    if not content:
        raise ValueError("文件中没有可检索文字，扫描件需先转为可选中文本")
    return content


def load_document(file_path: str) -> str:
    """按文件路径读取文档内容（兼容原版 electric RAGEngine 接口）。"""
    path = Path(file_path)
    suffix = path.suffix.lower()
    logger.info("开始解析文档: %s", file_path)
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError(f"不支持的文件类型: {suffix}。支持: {', '.join(sorted(ALLOWED_EXTENSIONS))}")
    data = path.read_bytes()
    text = extract_text(path.name, data)
    logger.info("文档解析完成: %s，字符数: %s", file_path, len(text))
    return text


def load_chunks(
    name: str,
    data: bytes,
    *,
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """提取文档文本并切分为重叠片段。"""
    content = extract_text(name, data)
    chunks = split_text(content, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    if len(chunks) > 1 and len(chunks[-1]) <= max(60, chunk_overlap):
        chunks[-2] = f"{chunks[-2]}\n{chunks[-1]}"
        chunks.pop()
    return chunks
