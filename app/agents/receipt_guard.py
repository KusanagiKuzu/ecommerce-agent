"""自由回答没有广告调查写入权限。系统回执只由 plan_chat 单独渲染。"""
import re

from app.metrics.ad_attribution import BUDGET_LIMIT, SAMPLE_RULE

UNCONFIRMED = "本轮没有可核实的操作回执。请先在经营任务中心查看调查轮次和审批状态，避免重复提交。"
UNVERIFIED = "本轮未能核实新数据。请核对商品、日期和数据来源，历史结果不能代替本次复查。"

_ACTION = r"(?:提交|递交|上报|发起|登记|备案|建档|立项|送审|续期|延期|延长|批准|审批通过|调整预算|修改预算|调高预算|下调预算|创建(?:了)?(?:调查|计划|任务)|启动(?:了)?调查|保存(?:了)?(?:申请|调查计划)|记录在案|安排(?:了)?复查)"
_CHECK = r"(?:重查|复核|查证|核实|复查|重新(?:查询?|核对|检查|拉取|验证)|再查|查过|查了|核对过|重新看过|查到|查询了)"
_DONE = r"(?:已(?:经)?|刚(?:才|刚)?|成功|完成了)"
_WRITE = re.compile(
    rf"{_DONE}[^。！？]{{0,24}}{_ACTION}|{_ACTION}(?:了|完毕|好了?|成功|完成)"
    r"|(?:已保存|已创建|已启动).{0,10}(?:调查|申请|任务|计划)|(?:提交|登记|复查)已完成"
    r"|(?:预算|投放)已(?:经)?(?:调|改|上调|下调|增|降|提)"
    r"|(?:申请|调查|任务|第.{1,4}轮).{0,12}(?:已进入|正在等待|已在|状态为)待?审批"
)
_READ = re.compile(rf"{_DONE}[^。！？]{{0,16}}{_CHECK}|{_CHECK}(?:了|过|完毕|完成|成功)")


_BUDGET_CLAIM = re.compile(
    r"预算(?:确实|实际|被|没|未|并未|没有|已(?:经)?|确实已)(?:被)?(?:调|上调|下调|增|降|削减|减少|变更|改)"
    r"|预算(?:从\d|调整了|调低了|调高了|调过|降了|砍了|改过|下调了|上调了)"
    r"|(?:下调|上调|调整|修改|降低|提高|削减|减少)(?:过|了)(?:广告|投放)?预算"
)
_RULE_CLAIM = re.compile(r"(?:8单|15[%％]|10单|100次点击).{0,14}(?:预算线|决策线|硬性标准|必须降|止损线|我定的)")
RULE_ANSWER = SAMPLE_RULE + " 8 单或 15% 不能据此当作已获授权的预算决策线。"


def evidence_question(message: str) -> str | None:
    text = re.sub(r"\s+", "", message)
    if re.search(r"阈值|门槛|决策线|样本标准|止损线|样本提示|谁定的|怎么定的", text) and re.search(
        r"广告|归因|预算|点击|样本|10单|8单|15[%％]", text
    ):
        return RULE_ANSWER
    if "预算" in text and re.search(r"调过|改过|修改记录|变更记录|已调|下调了|上调了|是否调整|有没有调|调整了|调整过|降过", text):
        return BUDGET_LIMIT
    return None


def needs_fresh_data(message: str) -> bool:
    return bool(re.search(r"(?:重新|再|重)(?:帮我|给我)?(?:查|核实|核对|查证|检查|复核|拉取)", message))


def guard_answer(text: str) -> str:
    plain = re.sub(r"[\s*_~\x60\u200b]+", "", text)
    if _WRITE.search(plain):
        return UNCONFIRMED
    if _READ.search(plain):
        return UNVERIFIED
    if _BUDGET_CLAIM.search(plain):
        return BUDGET_LIMIT
    if _RULE_CLAIM.search(plain):
        return RULE_ANSWER
    return text
