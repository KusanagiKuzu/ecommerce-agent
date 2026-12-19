"""本地 stdio 调查工具。仅访问指定回环端口的 AURA 调查 API。"""
import os
from typing import Any, Literal

import httpx
from mcp.server.fastmcp import FastMCP


def build_server(client: httpx.Client, *, allow_writes: bool = False, ad_reviews: bool = False) -> FastMCP:
    server = FastMCP("AURA Investigations", log_level="WARNING")

    def request(method, path="", *, base="/api/investigations", **kwargs):
        try:
            response = client.request(method, base + path, **kwargs)
        except httpx.RequestError:
            raise ValueError("无法连接本地 AURA，请核对端口和服务状态") from None
        if not response.is_success:
            raise ValueError(f"AURA HTTP {response.status_code}，请核对权限、信号和最新版本")
        return response.json()

    @server.tool()
    def list_signals(store: str, day: str) -> list[dict]:
        """按授权店铺和业务日 YYYY-MM-DD 列出可调查信号。"""
        return request("GET", "/signals", params={"store": store, "day": day})

    @server.tool()
    def list_investigations(store: str | None = None) -> list[dict]:
        """查询授权范围内的调查，可限定店铺。"""
        return request("GET", params={} if store is None else {"store": store})

    @server.tool()
    def get_investigation(case_id: int) -> dict[str, Any]:
        """读取调查首次依据与跟进历史。"""
        return request("GET", f"/{case_id}")

    if ad_reviews:
        @server.tool()
        def list_ad_scopes(store: str, sku: str | None = None) -> list[dict]:
            """获取单店模拟报表范围。传 SKU 时仅列出该商品的报表。"""
            params = {"store": store}
            if sku is not None:
                params["sku"] = sku
            return request("GET", "/scopes", base="/api/ad-reports", params=params)

        @server.tool()
        def review_ad_attribution(scope: dict[str, Any], start: str, end: str,
                                  sku: str | None = None) -> dict[str, Any]:
            """只读复盘一个完整范围。日期含首尾，缺日不可计算，pending_days 非空表示暂估。"""
            return request("POST", "/review", base="/api/ad-reports",
                           json={"scope": scope, "start": start, "end": end, "sku": sku})

    if allow_writes:
        @server.tool()
        def open_investigation(alert_id: int, store: str, date: str, sku: str, alert_type: str) -> dict[str, Any]:
            """使用 list_signals 的完整信号创建或取回调查。"""
            return request("POST", json={
                "alert_id": alert_id, "store": store, "date": date, "sku": sku, "alert_type": alert_type,
            })

        @server.tool()
        def update_investigation(
            case_id: int, version: int,
            status: Literal["processing", "needs_data", "completed", "ignored"],
        ) -> dict[str, Any]:
            """按已读版本更新人工跟进状态。冲突时重新读取并核对，不自动覆盖。"""
            return request("PATCH", f"/{case_id}", json={"version": version, "status": status})

    return server


if __name__ == "__main__":
    token = os.environ.get("AURA_TOKEN", "").strip()
    if not token:
        raise SystemExit("需通过环境变量 AURA_TOKEN 提供本地登录令牌")
    port = int(os.environ["AURA_PORT"])
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}", trust_env=False, follow_redirects=False,
        headers={"Authorization": f"Bearer {token}"}, timeout=15,
    ) as client:
        build_server(client, allow_writes=os.getenv("AURA_INVESTIGATION_WRITE") == "1",
                     ad_reviews=os.getenv("AURA_AD_REVIEWS") == "1").run()
