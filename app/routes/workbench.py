"""AURA v2 单一模块化 AI 工作台 API 路由（Round 3：支持自定义模块与可行性预检）。"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Literal

from fastapi.responses import StreamingResponse

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.agents.llm import build_llm_client
from app.auth.dependencies import get_current_admin, get_current_user
from app.auth.schemas import UserInfo
from app.deps import get_db
from app.routes import chat, competitors
from app.services import business_plans, workbench as svc, workbench_multimodal
from app.services.task_center import TaskFilter, list_tasks

router = APIRouter(
    prefix="/api/workbench",
    tags=["AI 模块化工作台"],
    dependencies=[Depends(get_current_user)],
)


class ModelRequest(BaseModel):
    role: Literal["text_llm", "vision_llm", "asr_llm"]
    base_url: str = Field(default="", max_length=300)
    model: str = Field(default="", max_length=120)
    api_key: str | None = Field(default=None, max_length=500, repr=False)


class SaveModelRequest(ModelRequest):
    clear_key: bool = False


@router.get("/settings/models")
def read_models(db: Session = Depends(get_db), user: UserInfo = Depends(get_current_user)):
    return {**svc.get_model_settings_view(db), "can_edit": user.role == "admin"}


@router.put("/settings/models", dependencies=[Depends(get_current_admin)])
def save_model(payload: SaveModelRequest, request: Request, db: Session = Depends(get_db)):
    try:
        view = svc.save_model_settings(db, **payload.model_dump())
    except ValueError:
        raise HTTPException(422, "请检查模型服务地址，不要包含鉴权信息或查询参数") from None
    if payload.role == "text_llm":
        request.app.state.llm = build_llm_client(svc.text_model_config(db))
    return {**view, "can_edit": True}


@router.post("/settings/models/test", dependencies=[Depends(get_current_admin)])
def check_model(payload: ModelRequest, db: Session = Depends(get_db)):
    return svc.test_model_settings(db, **payload.model_dump())


@router.get("/cache/stats")
def cache_stats(db: Session = Depends(get_db)):
    return svc.get_item_cache_stats(db)


@router.delete("/cache", dependencies=[Depends(get_current_admin)])
def clear_cache(db: Session = Depends(get_db)):
    return svc.clear_item_cache(db)


class CreateTaskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=2000)
    store: str = Field(min_length=1, max_length=100)
    sku: str = Field(min_length=1, max_length=100)
    platform: str = Field(default="", max_length=32)
    action_type: str = Field(default="advice", min_length=1, max_length=64)


@router.post("/create-task")
def create_task(payload: CreateTaskRequest, user: UserInfo = Depends(get_current_user),
                db: Session = Depends(get_db)):
    return business_plans.propose_advice(db, user.username, **payload.model_dump())


class TaskActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(strict=True, gt=0)
    action: Literal["approve", "renew", "deny", "pause", "resume", "cancel", "retry"]


@router.get("/tasks")
def list_workbench_tasks(
    status: TaskFilter = "all",
    store: str = Query("", max_length=100),
    q: str = Query("", max_length=128),
    page: int = Query(1, ge=1, le=1_000_000),
    page_size: int = Query(20, ge=1, le=100),
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_tasks(db, user.username, status=status, store=store, q=q, page=page, page_size=page_size)


@router.get("/tasks/{case_id}")
def get_workbench_task(case_id: int, user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    plan = business_plans.read(db, user.username, case_id)
    if not plan:
        raise HTTPException(404, "经营任务不存在")
    return plan


@router.post("/tasks/{case_id}/action")
def act_workbench_task(
    case_id: int,
    payload: TaskActionRequest,
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return business_plans.change(db, user.username, case_id, payload.version, payload.action)


class ComposeRequest(BaseModel):
    chat_mode: Literal["auto", "plan", "chat"] = "auto"
    message: str = Field(default="", max_length=2000)
    images: list[str] = Field(default_factory=list, max_length=3)
    playbook: dict[str, Any]


class RunOptions(BaseModel):
    paid_item_limit: int = Field(default=2, ge=1, le=2, strict=True)
    force_refresh: bool = Field(default=False, strict=True)
    allow_live_mcp: bool = False
    allow_concept_draft: bool = False
    allow_paid_detail: bool = Field(default=False, strict=True)
    use_knowledge_base: bool = Field(default=False, strict=True)
    allow_paid_reviews: bool = Field(default=False, strict=True)
    allow_vision: bool = False


class WorkbenchRunRequest(RunOptions):
    playbook: dict[str, Any]
    block_ids: list[str] | None = None


class RunBlockRequest(RunOptions):
    block: dict[str, Any]
    target: dict[str, Any] = Field(default_factory=dict)
    context_outputs: dict[str, Any] = Field(default_factory=dict)


class SavePlaybookRequest(BaseModel):
    playbook: dict[str, Any]


class CustomModuleCheckRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)
    params_schema: list[dict[str, Any]] = Field(default_factory=list)
    prompt_template: str = Field(default="", max_length=2000)
    allow_network: bool = False


class CustomModuleSaveRequest(CustomModuleCheckRequest):
    id: str | None = None
    feasibility: dict[str, Any] = Field(default_factory=dict)


@router.get("/stores")
def list_stores(user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.list_stores(db, user)


@router.delete("/stores/{store_name:path}")
def delete_store(store_name: str, user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    # Starlette already decoded the path, including literal percent escapes in names.
    if not store_name.strip():
        raise HTTPException(400, "店铺名不能为空")
    return svc.delete_store(db, store_name, user)


@router.get("/bootstrap")
def get_bootstrap(
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.bootstrap_data(db, user.username)


class WatchRequest(competitors.WatchCreate):
    platform: str = Field(default="", max_length=20)
    product_id: str = Field(default="", max_length=120)
    url: str = Field(default="", max_length=1000)
    product_type: str = Field(default="未分类", min_length=1, max_length=120)
    initial_snapshot: dict[str, Any] | None = None


@router.post("/watches")
def post_watch(body: WatchRequest, db: Session = Depends(get_db)):
    try:
        return svc.add_watch(db, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/watches/{watch_id}/collect")
async def collect_watch(watch_id: int, db: Session = Depends(get_db)):
    result = await competitors.collect_watch_now(watch_id, db)
    if isinstance(result, dict) and result.get("status") == "completed":
        result["history"] = svc.watch_snapshots(db, watch_id)
    return result


@router.post("/watches/{watch_id}/report")
def report_watch(watch_id: int, request: Request, db: Session = Depends(get_db)):
    return competitors.watch_report(watch_id, request, db)


class ProductCopyRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}
    product_name: str = Field(min_length=1, max_length=1500)
    platform: str = Field(default="通用", max_length=30)
    highlights: str | list[str] = Field(default="", max_length=8000)
    target_audience: str = Field(default="", max_length=1000)
    tone: str = Field(default="", max_length=300)


@router.post("/generate-copy")
def generate_product_copy(body: ProductCopyRequest, request: Request,
                          user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    platform = svc.PLATFORM_NAMES.get(body.platform, body.platform)
    highlights = body.highlights if isinstance(body.highlights, str) else "、".join(body.highlights)
    product = "\n".join(f"{label}：{value}" for label, value in (
        ("商品", body.product_name), ("平台", platform), ("卖点", highlights),
        ("目标人群", body.target_audience), ("语气", body.tone),
    ) if value)
    if len(product) > 12000:
        raise HTTPException(422, "商品资料过长，请精简卖点")
    payload = chat.CopyRequest(
        product=product, keywords=body.product_name,
        platform=platform if platform in ("天猫", "京东", "抖音", "小红书") else "通用",
    )
    return chat.generate_copy(payload, request, user, db)


@router.post("/validate")
def validate_playbook(payload: SavePlaybookRequest):
    return svc.validate_playbook_composition(payload.playbook)


@router.post("/compose")
def post_compose(
    payload: ComposeRequest,
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not payload.message.strip() and not payload.images:
        raise HTTPException(422, "请输入内容或上传图片")
    stores = [row["store"] for row in svc.list_stores(db, user)]
    llm = getattr(request.app.state, "llm", None)
    return svc.compose_playbook(
        llm,
        payload.message,
        payload.playbook,
        stores,
        chat_mode=payload.chat_mode,
        images=payload.images,
        custom_modules=svc.list_custom_modules(db, user.username),
        db=db,
        rag_engine=getattr(request.app.state, "rag_engine", None),
        owner_id=user.username,
    )


@router.post("/transcribe")
def post_transcribe(
    file: UploadFile = File(...),
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        data = file.file.read(workbench_multimodal.MAX_AUDIO_BYTES + 1)
        return workbench_multimodal.transcribe_audio(
            svc._model_config(db, "asr_llm"), data, file.content_type or "", file.filename or "",
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/clarify")
def post_clarify(payload: SavePlaybookRequest, request: Request):
    return svc.clarify(request.app.state.llm, payload.playbook)


class CacheRequest(BaseModel):
    force_refresh: bool = Field(default=False, strict=True)
    list_title: str | None = None
    list_price: float | None = None


class VisionRequest(CacheRequest):
    product_id: str = Field(default="", max_length=128)
    name: str = Field(default="", max_length=1000)
    image_url: str | None = Field(default=None, max_length=4096)
    platform: str = ""
    price: float | None = None


@router.post("/vision-analyze")
async def post_vision(payload: VisionRequest, request: Request, db: Session = Depends(get_db)):
    return await svc.vision_analyze(
        request.app.state.settings, payload.name, payload.image_url, payload.platform, payload.price,
        db=db, product_id=payload.product_id, force_refresh=payload.force_refresh,
    )


class ItemReviewsRequest(CacheRequest):
    platform: str
    product_id: str = Field(min_length=1, max_length=100)
    title: str = Field(default="", max_length=1000)


@router.post("/item-reviews", summary="按次查询官方商品评论")
async def post_item_reviews(payload: ItemReviewsRequest, user: UserInfo = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    result = await svc.fetch_official_reviews(db, payload.platform, payload.product_id.strip(),
                                              force_refresh=payload.force_refresh)
    return {"status": "done" if result["ok"] else "error", "reviews": result["reviews"],
            "credits_used": result.get("credits_used"), "message": result["message"],
            **{k: result[k] for k in svc.CACHE_FIELDS if k in result}}


class ItemDetailRequest(CacheRequest):
    prefer_official: bool = Field(default=True, strict=True)
    pending_task: str | None = Field(default=None, max_length=64)
    platform: str
    product_id: str | int | None = None
    url: str | None = Field(default=None, max_length=4096)
    name: str = Field(default="", max_length=1000)


@router.post("/item-detail", summary="查询官方单品详情")
async def post_item_detail(payload: ItemDetailRequest, request: Request,
                           user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    state = request.app.state
    if not hasattr(state, "workbench_tasks"):
        state.workbench_tasks = {}
    try:
        return await svc.item_detail(
            db, payload.platform, str(payload.product_id or ""), payload.url, payload.name,
            prefer_official=payload.prefer_official, force_refresh=payload.force_refresh,
            list_title=payload.list_title, list_price=payload.list_price,
            pending_task=payload.pending_task, tasks=state.workbench_tasks, owner=user.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _user_knowledge(state, username):
    from functools import partial
    from types import SimpleNamespace

    from app.rag.rag_engine import RAGEngine

    engine = getattr(state, "rag_engine", None)
    if isinstance(engine, RAGEngine):
        return SimpleNamespace(search=partial(engine.search, owner_id=username))
    return engine


@router.post("/run-block")
async def post_run_block(
    payload: RunBlockRequest,
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    state = request.app.state
    if not hasattr(state, "workbench_tasks"):
        state.workbench_tasks = {}
    llm = getattr(state, "llm", None)
    return await svc.execute_block(
        db,
        llm,
        payload.block,
        payload.target,
        settings=state.settings, tasks=state.workbench_tasks, owner=user.username,
        use_knowledge_base=payload.use_knowledge_base, rag_engine=_user_knowledge(state, user.username),
        allow_live_mcp=payload.allow_live_mcp,
        allow_concept_draft=payload.allow_concept_draft,
        context_outputs=payload.context_outputs,
        paid_item_limit=payload.paid_item_limit, force_refresh=payload.force_refresh,
        allow_paid_detail=payload.allow_paid_detail, allow_paid_reviews=payload.allow_paid_reviews,
        allow_vision=payload.allow_vision,
    )


def _runner(payload, request, user, db):
    plan = payload.playbook
    blocks = plan.get("blocks")
    if not isinstance(plan.get("id"), str) or not plan["id"] or not isinstance(blocks, list):
        raise HTTPException(422, "请提供方案编号与模块列表")
    ids = set()
    for block in blocks:
        if (not isinstance(block, dict) or not isinstance(block.get("id"), str)
                or not block["id"] or not block.get("type") or block["id"] in ids):
            raise HTTPException(422, "模块类型或编号无效")
        ids.add(block["id"])
    if set(payload.block_ids or []) - ids:
        raise HTTPException(422, "找不到要运行的模块")
    state = request.app.state
    if not hasattr(state, "workbench_tasks"):
        state.workbench_tasks = {}
    options = payload.model_dump(exclude={"playbook"})
    options["rag_engine"] = _user_knowledge(state, user.username)

    async def run(emit=None):
        outputs = await svc.run_playbook(
            db, getattr(state, "llm", None), plan, owner=user.username, settings=state.settings,
            tasks=state.workbench_tasks, emit=emit, **options,
        )
        svc.save_playbook(db, user.username, plan["id"], {**plan, "last_outputs": outputs})
        return {"outputs": outputs, "playbook_id": plan["id"]}

    return run


@router.post("/run")
async def post_run(payload: WorkbenchRunRequest, request: Request,
                   user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    return await _runner(payload, request, user, db)()


@router.post("/run-stream")
async def post_run_stream(payload: WorkbenchRunRequest, request: Request,
                          user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    run = _runner(payload, request, user, db)
    queue = asyncio.Queue()

    async def emit(event):
        await queue.put(event)
        await asyncio.sleep(0)

    async def produce():
        try:
            result = await run(emit)
            await queue.put({"type": "done", **result})
        except Exception:
            db.rollback()
            logging.getLogger(__name__).exception("方案执行或保存失败")
            await queue.put({"type": "error", "text": "方案执行或保存失败"})
        finally:
            await queue.put(None)

    async def stream():
        task = asyncio.create_task(produce())
        try:
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.2)
                except asyncio.TimeoutError:
                    continue
                if event is None:
                    break
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class SaveRunInstanceRequest(BaseModel):
    snapshot: dict[str, Any]
    summary: str = ""


@router.get("/runs")
def get_all_runs(user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.list_run_instances(db, user.username, None, limit=50)


@router.get("/playbooks/{playbook_id}/runs")
def get_runs(playbook_id: str, user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.list_run_instances(db, user.username, playbook_id)


@router.post("/playbooks/{playbook_id}/runs")
def post_run_instance(
    playbook_id: str,
    payload: SaveRunInstanceRequest,
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.save_run_instance(db, user.username, playbook_id, payload.snapshot, payload.summary)


@router.delete("/runs/{instance_id}")
def remove_run_instance(instance_id: str, user: UserInfo = Depends(get_current_user), db: Session = Depends(get_db)):
    if not svc.delete_run_instance(db, user.username, instance_id):
        raise HTTPException(404, "分析档案不存在")
    return {"deleted": True}


@router.put("/playbooks/{playbook_id}")
def put_playbook(
    playbook_id: str,
    payload: SavePlaybookRequest,
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.save_playbook(db, user.username, playbook_id, payload.playbook)


@router.delete("/playbooks/{playbook_id}")
def remove_playbook(
    playbook_id: str,
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not svc.delete_playbook(db, user.username, playbook_id):
        raise HTTPException(404, "方案不存在")
    return {"ok": True}


@router.post("/custom-modules/check")
def post_check_custom_module(
    payload: CustomModuleCheckRequest,
    request: Request,
):
    llm = getattr(request.app.state, "llm", None)
    return svc.check_custom_module_feasibility(
        llm,
        payload.name,
        payload.description,
        payload.params_schema,
        payload.prompt_template,
        payload.allow_network,
    )


@router.post("/custom-modules")
def post_save_custom_module(
    payload: CustomModuleSaveRequest,
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.save_custom_module(
        db,
        user.username,
        module_id=payload.id,
        name=payload.name,
        description=payload.description,
        params_schema=payload.params_schema,
        prompt_template=payload.prompt_template,
        allow_network=payload.allow_network,
        feasibility=payload.feasibility,
    )


@router.delete("/custom-modules/{module_id}")
def remove_custom_module(
    module_id: str,
    user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not svc.delete_custom_module(db, user.username, module_id):
        raise HTTPException(404, "自定义模块不存在")
    return {"ok": True}
