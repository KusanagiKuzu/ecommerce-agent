"""本机样本的只读状态监控，不读取对话正文，不提供网络端点。"""
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from threading import Event, Thread

from sqlalchemy import func, select


def usage(home):
    path = home.parent / "jd-p2-usage.sqlite"
    if not path.is_file():
        return {"limit": None, "attempts": 0, "receipts": 0, "tokens": 0, "pending": 0}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("""SELECT (SELECT calls FROM limits WHERE sample=?), count(*),
            count(DISTINCT receipt), coalesce(sum(prompt+completion),0),
            count(*) - count(receipt) FROM attempts WHERE sample=?""", (home.name, home.name)).fetchone()
    return dict(zip(("limit", "attempts", "receipts", "tokens", "pending"), row))


def snapshot(sessions, home):
    if not sessions.kw.get("info", {}).get("jd_simulation"):
        raise ValueError("仅允许监控独立模拟库")
    from app.db.models import ConversationMessage, Investigation
    from app.services.simulated_store import clock, trials
    with sessions() as db:
        day, decision = db.execute(select(clock.c.through, clock.c.decision.is_not(None))).one()
        messages = dict(db.execute(select(ConversationMessage.role, func.count())
                                   .group_by(ConversationMessage.role)).all())
        cases = db.scalar(select(func.count()).select_from(Investigation))
        statuses = db.scalars(select(trials.c.state["status"].as_string()).order_by(trials.c.case_id)).all()
    return dict(day=str(day), waiting=decision, cases=cases, statuses=statuses,
                questions=messages.get("user", 0), replies_and_reports=messages.get("assistant", 0),
                stopped=(home / "STOP").exists(), **usage(home))


@contextmanager
def observe(sessions, home):
    done = Event()
    target = home / "monitor.jsonl"

    def record(state):
        entry = dict(time=datetime.now().astimezone().isoformat(timespec="seconds"), **state)
        with target.open("a", encoding="utf8") as stream:
            stream.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def poll(last):
        while not done.wait(3):
            try:
                current = snapshot(sessions, home)
                if current != last:
                    record(current)
                    last = current
            except Exception:
                # 暂时无法取得状态不能当作零调用，也不记录异常中的连接信息。
                if last is not None:
                    record({"event": "unavailable"})
                    last = None

    initial = snapshot(sessions, home)
    record(dict(event="start", **initial))
    worker = Thread(target=poll, args=(initial,), daemon=True)
    worker.start()
    try:
        yield
    finally:
        done.set()
        worker.join(10)
        record(dict(event="end", **snapshot(sessions, home)))
