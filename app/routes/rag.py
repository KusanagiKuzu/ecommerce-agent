"""RAG 知识库管理、检索与智能问答路由 —— 融合原版问答/文件夹/公众号导入与多格式文件去重管理。"""
from __future__ import annotations

from pathlib import Path, PurePosixPath

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from app.agents.llm import ModelError
from app.auth.dependencies import get_current_user
from app.auth.schemas import UserInfo
from app.deps import get_db
from app.importers.tabular import MAX_UPLOAD_BYTES
from app.importers.wechat_article import article_to_markdown, fetch_wechat_article
from app.rag.config import ALLOWED_EXTENSIONS
from app.rag.rag_engine import RAGEngine

router = APIRouter(prefix="/api/rag", tags=["知识库"])

_rag_engine: RAGEngine | None = None


class RagChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    question: str = Field(..., min_length=1, max_length=2000)


class ImportFolderRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    folder_path: str = Field(..., min_length=1, max_length=1024)


class ImportWechatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    url: str = Field(..., min_length=1, max_length=2048)


class SourceItem(BaseModel):
    ref: str = ""
    source: str
    chunk_index: int
    file_type: str = ""
    score: float = 0.0
    snippet: str = ""


class RagChatResponse(BaseModel):
    answer: str
    sources: list[SourceItem]
    mode: str = "keyword"


def init_rag_engine(engine: RAGEngine | None) -> None:
    """兼容原版模块级注入。"""
    global _rag_engine
    _rag_engine = engine


def _resolve_engine(request: Request) -> RAGEngine:
    engine = getattr(request.app.state, "rag_engine", None) or _rag_engine
    if engine is None:
        raise HTTPException(status_code=503, detail="RAG 知识库引擎未初始化")
    return engine


@router.get("/health")
def health(
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
) -> dict:
    engine = _resolve_engine(request)
    reason = (getattr(engine.embedding_service, "last_error", "") or engine.retriever.last_error
              or engine.index_error)
    label = "混合检索正常" if engine.vector_store is not None else "关键词检索"
    return {
        "status": "ok",
        "status_label": "向量服务暂不可用，已降级" if reason else label,
        "degraded_reason": reason,
        "mode": engine.mode,
        "document_count": engine.document_count(db=db, owner_id=user.username),
        "chunk_count": engine.chunk_count(db=db, owner_id=user.username),
    }


@router.get("/documents")
def list_documents(
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
    include_builtin: bool = False,
) -> list[dict]:
    scopes = ("user", "system", "domain") if include_builtin else ("user",)
    return _resolve_engine(request).list_documents(
        db=db, owner_id=user.username, namespaces=scopes
    )


@router.get("/documents/{doc_id}")
def get_document(
    doc_id: int,
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
) -> dict:
    doc = _resolve_engine(request).get_document(doc_id, db=db, owner_id=user.username)
    if not doc:
        raise HTTPException(status_code=404, detail="知识文档不存在")
    return doc


@router.delete("/documents/{doc_id}")
def delete_document(
    doc_id: int,
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
) -> dict:
    deleted = _resolve_engine(request).delete_document(doc_id, db=db, owner_id=user.username)
    if not deleted:
        raise HTTPException(status_code=404, detail="知识文档不存在")
    return {"deleted": True, "id": doc_id}


@router.get("/search")
def search_knowledge(
    q: str,
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
    include_builtin: bool = False,
) -> list[dict]:
    cleaned = (q or "").strip()
    if not cleaned:
        return []
    scopes = ("user", "system", "domain") if include_builtin else ("user",)
    return _resolve_engine(request).search(
        cleaned[:4000], db=db, owner_id=user.username, namespaces=scopes
    )


@router.post("/upload")
def upload_document(
    request: Request,
    file: UploadFile = File(...),
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
) -> dict:
    name = PurePosixPath((file.filename or "").replace("\\", "/")).name
    if not name or len(name) > 255:
        raise HTTPException(status_code=422, detail="文件名无效")
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=422,
            detail="支持 TXT、MD、DOCX、PDF、CSV 和 XLSX 格式文档",
        )
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 10 MB")
    try:
        result = _resolve_engine(request).process_bytes(name, data, db=db, owner_id=user.username)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail="文件无法解析，请检查格式") from exc
    return {**result, "message": "upload success"}


@router.post("/import-folder")
def import_folder(
    body: ImportFolderRequest,
    request: Request,
    user: UserInfo = Depends(get_current_user),
) -> dict:
    try:
        result = _resolve_engine(request).import_folder(body.folder_path, owner_id=user.username)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"文件夹导入失败：{exc}") from exc
    return {**result, "message": "import complete"}


@router.post("/import-wechat")
def import_wechat(
    body: ImportWechatRequest,
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
) -> dict:
    try:
        article = fetch_wechat_article(body.url)
        title_label = f"{article.title}.md"
        result = _resolve_engine(request).process_text(
            article_to_markdown(article),
            source=article.url,
            title=title_label,
            file_type="wechat",
            db=db, owner_id=user.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信公众号文章导入失败：{exc}") from exc
    return {
        **result,
        "title": article.title,
        "author": article.author,
        "message": "wechat article imported",
    }


@router.post("/chat", response_model=RagChatResponse)
def rag_chat(
    body: RagChatRequest,
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
) -> RagChatResponse:
    try:
        result = _resolve_engine(request).answer_question(body.question, db=db, owner_id=user.username)
    except ModelError:
        raise
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"知识库问答失败：{exc}") from exc
    return RagChatResponse(**result)
