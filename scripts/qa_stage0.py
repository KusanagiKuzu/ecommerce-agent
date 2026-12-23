"""阶段 0 正常网页检查。默认不调用模型，--live 仅用于已授权的单次验证。"""
import argparse
import os
import re
import secrets
import sys
import threading
import time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from subprocess import check_output

import httpx
import psycopg
import uvicorn
from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT / ".venv/stage0-tools"))
from playwright.sync_api import sync_playwright

NAME = "模拟验收保温杯"
QUESTION = "帮我分析一下近三天的营业状态"


def docker(*args, **kwargs):
    return check_output(["docker", *args], text=True, timeout=40, **kwargs).strip()


@contextmanager
def database():
    password = secrets.token_hex(24)
    container = docker("run", "--pull=never", "--rm", "-d", "-p", "127.0.0.1::5432",
                       "-e", "POSTGRES_PASSWORD", "postgres:16-alpine",
                       env=dict(os.environ, POSTGRES_PASSWORD=password))
    try:
        port = int(docker("port", container, "5432/tcp").split(":")[-1])
        for _ in range(60):
            try:
                with psycopg.connect(host="127.0.0.1", port=port, user="postgres",
                                     password=password, connect_timeout=2):
                    break
            except psycopg.OperationalError:
                time.sleep(.5)
        else:
            raise RuntimeError("测试库未就绪")
        yield f"postgresql+psycopg://postgres:{password}@127.0.0.1:{port}/postgres"
    finally:
        docker("stop", container)


@contextmanager
def serve(app):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(.05)
        else:
            raise RuntimeError("网页启动失败")
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(15)
        if thread.is_alive():
            raise RuntimeError("后端没有退出")
        if hasattr(app.state, 'sessions'):
            app.state.sessions.kw["bind"].dispose()


def login(browser, base, password):
    page = browser.new_page()
    page.set_default_timeout(10000)
    page.goto(base + "/assistant")
    page.get_by_placeholder("请输入用户名").fill("admin")
    page.get_by_placeholder("请输入密码").fill(password)
    page.locator("button[type=submit]").click()
    page.get_by_placeholder("请输入密码").wait_for(state="hidden")
    page.goto(base + "/competitors")
    return page


def check_watch(page):
    page.get_by_text(NAME, exact=True).first.wait_for()
    print("PASS watch visible", flush=True)


@contextmanager
def capped_model():
    remaining = iter(range(3))

    def limit(fn):
        def wrapper(*args, **kwargs):
            if not str(kwargs.get("url") or args[-1]).startswith("https://api.deepseek.com/"):
                return fn(*args, **kwargs)
            if next(remaining, None) is None:
                raise RuntimeError("达到单次验收模型上限")
            kwargs["json"]["max_tokens"] = 800
            return fn(*args, **kwargs)
        return wrapper

    with patch.object(httpx, "post", limit(httpx.post)), patch.object(
        httpx.AsyncClient, "stream", limit(httpx.AsyncClient.stream)
    ):
        yield


def verify_receipt(calls, tools, answer):
    names = {label.rsplit(" · ", 1)[-1] for label in tools if isinstance(label, str)
             and (" · " not in label or label.startswith("本地经营数据 · "))}
    if not calls or not {"query_sales", "query_traffic"} <= names:
        raise RuntimeError("缺少本地经营工具回执或模型调用")
    compact = re.sub(r"\s+", "", answer).replace(",", "")
    if not re.search(r"(?<![\d.])3300(?!\d)", compact) or not re.search(r"(?<![\d.])33单", compact):
        raise RuntimeError("请核查三天合计销售额和订单数")


def check_balance(settings):
    if settings.deepseek_url.rstrip("/") != "https://api.deepseek.com" or not settings.deepseek_key:
        raise RuntimeError("需配置官方 DeepSeek")
    balance = httpx.get("https://api.deepseek.com/user/balance", trust_env=False,
                        headers={"Authorization": "Bearer " + settings.deepseek_key}).raise_for_status().json()
    if not balance["is_available"] or not any(
        b["currency"] == "CNY" and float(b["total_balance"]) >= 1 for b in balance["balance_infos"]
    ):
        raise RuntimeError("余额不足或不可核实")


def run(url, browser, live):
    password = secrets.token_hex(16)
    os.environ.update(DATABASE_URL=url, ADMIN_USERNAME="admin", ADMIN_DEFAULT_PASSWORD=password,
                      JWT_SECRET=secrets.token_hex(32), SCHEDULER_ENABLED="0", REDIS_URL=" ",
                      RAG_EMBEDDING_MODEL=" ", HF_HUB_OFFLINE="1", INVESTIGATIONS_ENABLED="1",
                      AD_REPORTS_ENABLED="1", LLM_PROVIDER="deepseek" if live else "missing")
    if not live:
        os.environ["DEEPSEEK_API_KEY"] = " "
    from app.env import Settings
    settings = Settings.from_env()
    if live:
        check_balance(settings)
    from app.main import app, create_app
    from app.db.models import StoreDaily, ConversationMessage, Watch
    with app.state.sessions.begin() as db:
        today = date.today()
        for offset in range(7):
            db.add(StoreDaily(store="模拟京东店", platform="jd", sku="TEST-CUP",
                              day=today - timedelta(days=offset), orders=10 + offset,
                              units=20 + offset, visitors=500, sales=1000 + 100 * offset))
    with serve(app) as base:
        page = login(browser, base, password)
        page.get_by_role("button", name="添加关注商品").first.click()
        page.get_by_placeholder("例如：便携风扇").fill("保温杯")
        page.get_by_placeholder("方便识别的简称").fill(NAME)
        page.get_by_placeholder("https://item.jd.com/...").fill("https://item.jd.com/123456789.html")
        page.get_by_role("button", name="添加关注", exact=True).click()
        check_watch(page)
        if live:
            page.goto(base + "/assistant")
            page.locator("textarea[aria-label]").first.fill(QUESTION)
            page.locator('button[aria-label="发送"]').click()
            print("submitted once", flush=True)
            for _ in range(600):
                with app.state.sessions() as db:
                    result = db.scalar(select(ConversationMessage).filter_by(role="assistant"))
                    if result:
                        print("saved", len(result.content), "chars", flush=True)
                        break
                page.wait_for_timeout(250)
            else:
                raise RuntimeError("无已保存的回答，禁止自动重试")
            page.locator(".markdown-body").first.wait_for()
        page.context.close()
    with serve(create_app()) as base:
        page = login(browser, base, password)
        check_watch(page)
        with app.state.sessions() as db:
            if db.scalars(select(Watch.name)).all() != [NAME]:
                raise RuntimeError("关注商品缺失或重复")
            if live:
                row = db.scalars(select(ConversationMessage).filter_by(role="assistant")).one()
                trace = row.metadata_json.get("trace", [])
                calls = [e for e in trace if e["type"] == "model_end" and e["status"] == "success"]
                tools = [e["tool"] for e in trace if e["type"] == "tool_end"]
                print("successful calls", len(calls), "tokens", sum(e.get("total_tokens", 0) for e in calls),
                      "tools", tools, flush=True)
                page.goto(base + "/assistant")
                if not page.locator(".markdown-body").count():
                    if page.locator('[title="展开会话历史栏"]').count():
                        page.locator('[title="展开会话历史栏"]').click()
                    page.get_by_text(QUESTION[:8], exact=False).first.click()
                page.locator(".markdown-body").first.wait_for()
                answer = page.locator(".markdown-body").first.inner_text()
                verify_receipt(calls, tools, answer)
                print("PASS restored history, local receipts, sales and orders")
        page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    with database() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            with capped_model():
                run(url, browser, args.live)
        finally:
            browser.close()
