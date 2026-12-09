"""Inspect the live MCP contract before protected chat and research calls."""
from types import SimpleNamespace

from app.services.tool_policy import PermissionDenied, authorize, current, descriptor, digest, execution, preview


def metadata(tool):
    return tool.model_dump(mode="json", by_alias=True, exclude_none=True)


def connection_ref(connection):
    return SimpleNamespace(id=getattr(connection, "id", None), name=getattr(connection, "name", "MCP"),
                           revision=getattr(connection, "revision", ""), transport=connection.transport)


class CheckedSession:
    def __init__(self, session, connection, timer):
        self.session = session
        self.connection = connection
        self.timer = timer

    async def list_tools(self, cursor=None):
        return await self.session.list_tools(cursor)

    async def call_tool(self, name, arguments=None, **kwargs):
        import asyncio
        from app.integrations.mcp_client import listed_tools, ensure_stdio_tool_allowed, tool_object

        args = arguments or {}
        turn = current.get()
        retry_key = (name, digest(args))
        if retry_key in turn.remote_refusals:
            raise PermissionDenied(turn.remote_refusals[retry_key])
        tools = await listed_tools(self.session)
        tool = next((t for t in tools if t.name == name), None)
        if not tool:
            raise PermissionDenied("当前 MCP 已移除该工具")
        annotations = getattr(tool, "annotations", None)
        if self.connection.transport == "stdio":
            ensure_stdio_tool_allowed(name, read_only_hint=getattr(annotations, "readOnlyHint", None))
        definition = metadata(tool)
        item = descriptor(self.connection, name, args, definition)
        actor_run = name in ("call-actor", "call_actor", "run-actor", "run_actor") or (
            name.endswith("-scraper") and ("--" in name or name.startswith("apify-slash-")))
        if actor_run:
            item["reason"] += "。包含读取本次返回的数据集，最多 50 条"
        grant = (self.connection.id, self.connection.revision, args.get("datasetId"))
        bundled = (name == "get-dataset-items" and isinstance(args.get("datasetId"), str)
                   and set(args) == {"datasetId", "limit"} and type(args["limit"]) is int
                   and 0 < args["limit"] <= 50 and grant in turn.dataset_grants)
        # Human response time is separate from the transport execution budget.
        loop = asyncio.get_running_loop()
        remaining = self.timer.when() - loop.time()
        self.timer.reschedule(None)
        try:
            request_id = await authorize(item, args, bundled=bundled)
        except PermissionDenied as exc:
            turn.remote_refusals[retry_key] = str(exc)
            raise
        finally:
            self.timer.reschedule(loop.time() + max(0, remaining))
        if request_id:
            latest = next((t for t in await listed_tools(self.session) if t.name == name), None)
            if latest is None or metadata(latest) != definition:
                raise PermissionDenied("审批期间工具定义已变化，请重新发起调用")
        if callable(turn.emit):
            turn.emit({"type": "tool_start", "tool": item["label"], "args": preview(args)})
        with execution(request_id):
            result = await self.session.call_tool(name, arguments, **kwargs)
        if actor_run and not result.isError:
            payload = tool_object(result) or {}
            ds = payload.get("defaultDatasetId")
            storages = payload.get("storages")
            if not ds and isinstance(storages, dict):
                datasets = storages.get("datasets")
                default = datasets.get("default") if isinstance(datasets, dict) else None
                ds = default.get("id") if isinstance(default, dict) else None
            if isinstance(ds, str):
                turn.dataset_grants.add((self.connection.id, self.connection.revision, ds))
        if bundled:
            turn.dataset_grants.discard(grant)
        return result
