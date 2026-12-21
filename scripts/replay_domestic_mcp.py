"""只读检查本机历史 MCP 快照，不访问供应商、模型或生产远端数据库。"""
import json
import sys
from collections import Counter
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.mcp_tools import MAX_TOOL_RESULT, _lookup_mcp_query_cache, _serialize_tool_payload
from app.db.models import McpQueryCache as Cache
from app.env import Settings
from app.integrations.kleardata import records
from app.integrations.mcp_adapter import _extract_error_from_items, normalize_search_item

PLATFORMS = {"tmall", "jd", "douyin", "taobao", "pdd", "1688", "xhs"}


def replay(sessions):
    counts = Counter()
    with sessions() as db:
        keys = db.execute(select(
            Cache.dataset, Cache.operation, Cache.normalized_params_hash, Cache.data_through
        ).where(Cache.dataset.in_(PLATFORMS), Cache.operation.in_(["query_metrics", "search_values"]))).all()
    for dataset, op, fingerprint, through in keys:
        payload = _lookup_mcp_query_cache(
            sessions, dataset=dataset, normalized_params_hash=fingerprint, data_through=through
        )
        rows = records(payload)
        if not rows or payload.get("error") or _extract_error_from_items(rows):
            counts[dataset, op, "invalid"] += 1
            continue
        # 明确标明回放。保留原始月度指标，商品别名只在商品行中补充。
        items = [normalize_search_item(row, dataset) if op == "query_metrics" else row for row in rows]
        body = _serialize_tool_payload(dict(
            dataset=dataset, operation=op, data_through=through, replay=True, results=items
        ), MAX_TOOL_RESULT)
        try:
            result = json.loads(body)
            valid = (result["replay"] and result["dataset"] == dataset and result["data_through"] == through
                     and result["results"] and len(body) <= MAX_TOOL_RESULT)
        except (ValueError, KeyError, TypeError):
            valid = False
        counts[dataset, op, "ok" if valid else "invalid"] += 1
    return counts


def main():
    url = make_url(Settings.from_env().database_url)
    if url.get_backend_name() != "postgresql" or url.host not in {"localhost", "127.0.0.1", "::1"} or url.query:
        raise SystemExit("仅支持本机 PostgreSQL 无附加参数连接。")
    engine = create_engine(url, connect_args={
        "connect_timeout": 4, "options": "-c default_transaction_read_only=on -c statement_timeout=5000"
    })
    try:
        counts = replay(sessionmaker(engine))
    except Exception as exc:
        raise SystemExit(f"本地快照读取失败 ({type(exc).__name__})") from None
    finally:
        engine.dispose()
    for key, n in sorted(counts.items()):
        print(*key, n)
    if not counts or any(k[-1] != "ok" for k in counts):
        raise SystemExit("缺少可用快照或存在异常，未向外部发起补查。")


if __name__ == "__main__":
    main()
