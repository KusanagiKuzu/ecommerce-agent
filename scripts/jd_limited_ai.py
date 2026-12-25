"""仅供本机阶段 7。模型只选择只读调查方向，通用聊天和工具不持有密钥。"""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from contextvars import ContextVar
from decimal import Decimal

import httpx

from app.services.jd_dialogue import PROMPT, TOPICS

BASE = "https://api.deepseek.com"
MODEL = "deepseek-flash"
NETWORK = ContextVar("jd_model_request", default=False)
# 既有两轮 dialogue、两轮 field 的原问题指纹。其他旧任务有独立输入格式。
HISTORY = {
    "aa0d8ef444f4964d10aa62378696d5396fc574892ee903960ead9c3fe822e69d",
    "d86435b1999954d40bcaef7847f998811bf4b23ed3679a87d6a508bdbbba4df2",
    "3ab31178ea1d007f32dd8fdd3d824d29c05d3823b619da2e34fe6297f7ba4bdf",
    "01f4b4f45005ea3706c2995fd07b75ba3c55fc75d373f77069ff1735c9aaf1d5",
    "7fe28c321374e184c911e19c9e7078589022b03e11dba86a067dad59a7177e66",
    "91ca22db655a0632257428d23756599e592d10b47129a132ef35eff6d6542fbc",
}


def request(method, path, key, **kwargs):
    token = NETWORK.set(True)
    try:
        return httpx.request(method, BASE + path, headers={"Authorization": "Bearer " + key},
                             timeout=20, trust_env=False, follow_redirects=False,
                             **kwargs).raise_for_status().json()
    finally:
        NETWORK.reset(token)


class LimitedRouter:
    api_key = "restricted"
    limited_routing = True

    def __init__(self, home, calls, key):
        if not key or not 1 <= calls <= 10:
            raise ValueError("缺少密钥或超出单场限次")
        self.home, self.calls, self._key = home, calls, key
        self.path = home.parent / "jd-p2-usage.sqlite"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS limits(sample TEXT PRIMARY KEY, calls INTEGER)")
            db.execute("""CREATE TABLE IF NOT EXISTS attempts(
                digest TEXT PRIMARY KEY, sample TEXT, sent TEXT DEFAULT CURRENT_TIMESTAMP,
                receipt TEXT, prompt INTEGER, completion INTEGER, hit INTEGER)""")
            db.execute("INSERT OR IGNORE INTO limits VALUES (?, ?)", (home.name, calls))
            if db.execute("SELECT calls FROM limits WHERE sample=?", (home.name,)).fetchone() != (calls,):
                raise ValueError("不可变更已有样本上限")

    def reserve(self, digest):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM attempts WHERE receipt IS NULL OR digest=?", (digest,)).fetchone():
                raise ValueError("有未核清调用或重复问题")
            used, = db.execute("SELECT count(*) FROM attempts WHERE sample=?", (self.home.name,)).fetchone()
            if used >= self.calls or (self.home / "STOP").exists():
                raise ValueError("本场已暂停")
            balance = request("GET", "/user/balance", self._key)
            if balance["is_available"] is not True or not any(
                    b["currency"] == "CNY" and Decimal(b["total_balance"]) >= 1
                    for b in balance["balance_infos"]):
                raise ValueError("余额不足或不可核实")
            if (self.home / "STOP").exists():
                raise ValueError("本场已暂停")
            db.execute("INSERT INTO attempts(digest,sample) VALUES (?,?)", (digest, self.home.name))

    def complete(self, messages, *, structured, concise):
        if not structured or not concise or len(messages) != 2 or messages[0] != {
                "role": "system", "content": PROMPT} or messages[1]["role"] != "user":
            raise ValueError("仅支持调查分类")
        item = json.loads(messages[1]["content"])
        question = item["question"]
        if (set(item) != {"prior", "question"} or item["prior"] not in TOPICS | {None, "budget"}
                or not re.fullmatch(r"[\u4e00-\u9fff，。！？、？,.!? ]{2,100}", question)
                or re.search(r"姓名|密码|电话|地址|身份证|微信|账号|邮箱|密钥|外部市场数据|采集", question)):
            raise ValueError("超出允许的输入范围")
        normalized = re.sub(r"\W", "", question)
        digest = hashlib.sha256(normalized.encode()).hexdigest()
        if not normalized or digest in HISTORY:
            raise ValueError("禁止重放")
        self.reserve(digest)
        result = request("POST", "/chat/completions", self._key, json={
            "model": MODEL, "stream": False, "max_tokens": 128, "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"}, "messages": [
                {"role": "system", "content": PROMPT},
                {"role": "user", "content": json.dumps(item, ensure_ascii=False)}]})
        usage = result["usage"]
        p, c, h = (usage[k] for k in ("prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens"))
        if (not all(type(v) is int for v in (p, c, h)) or not 0 <= h <= p or not 0 < c <= 128
                or p + c != usage["total_tokens"] or not result["id"]):
            raise ValueError("用量待核实")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE attempts SET receipt=?,prompt=?,completion=?,hit=? WHERE digest=?",
                       (result["id"], p, c, h, digest))
        return result["choices"][0]["message"]
