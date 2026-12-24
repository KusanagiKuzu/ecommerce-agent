"""京东模拟店专用。仅在隔离启动器中建表，经营时钟不改变系统时间。"""
from datetime import date, timedelta
from decimal import Decimal
from random import Random

from sqlalchemy import JSON, Integer, Column, Date, MetaData, String, Table, insert, select, update

from app.db.models import StoreDaily
from app.db.session import begin_immediate, dialect_insert

STORE = "京东保温杯（模拟）"
CATALOG = tuple(f"{style}-{size}ml-{color}" for style in ("通勤", "运动", "轻量", "真空")
                for size in (350, 500, 750) for color in ("黑", "白", "蓝"))
metadata = MetaData()
clock = Table("simulation_clock", metadata, Column("mode", String, primary_key=True),
              Column("origin", Date, nullable=False), Column("through", Date),
              Column("decision", String))


trials = Table("simulation_price_trials", metadata,
               Column("case_id", Integer, primary_key=True), Column("state", JSON, nullable=False))


def daily(day, origin):
    for index, sku in enumerate(CATALOG):
        rng = Random(f"jd-cups-v1/{day}/{sku}")
        price = 69 + (index // 3) * 5
        visitors = rng.randint(55, 180)
        orders = max(1, round(visitors * rng.uniform(.025, .065)))
        units = orders + rng.randint(0, 2)
        spend = rng.randint(8, 30)
        stock = rng.randint(75, 230)
        age = (day - origin).days
        if index == 3:
            # 验证订单与售出件数反向变化，客户工具只读取结果。
            slot = age + 5
            if 0 <= slot < 6:
                visitors = (3300, 3300, 3400, 3200, 3300, 3300)[slot]
                orders = (165, 165, 170, 108, 105, 101)[slot]
                units = (170, 170, 175, 180, 180, 180)[slot]
            else:
                visitors = rng.randint(3100, 3500)
                orders = round(visitors * (.032 if age > 0 else .05))
                units = orders + 5
            stock += 500
            spend *= 10
        if index == 12 and -2 <= age <= 2:
            stock = 2
        if index == 22 and -3 <= age <= 0:
            spend *= 12
        refunds = int(rng.random() < .08)
        yield dict(store=STORE, platform="jd", day=day, sku=sku, visitors=visitors,
                   orders=orders, units=units, sales=price * units, stock=stock,
                   refunds=refunds, refund_amount=refunds * price, ad_spend=spend,
                   product_cost=(units - refunds) * (price // 2), logistics_fee=orders * 6,
                   platform_fee=Decimal("0.05") * price * (units - refunds))


def advance(sessions, target: date, *, mode="daily", origin=None, decision_at=None):
    """目标日含当日。首次建账 180 天，锁住游标后只追加，缺报不自动覆盖。"""
    if mode not in ("daily", "accelerated") or (mode == "accelerated" and not origin):
        raise ValueError("加速副本必须指定起点")
    start = origin or target
    if start > target:
        raise ValueError("目标早于起点")
    with sessions.begin() as db:
        begin_immediate(db)
        if db.get_bind().dialect.name == "postgresql":
            db.connection().exec_driver_sql("LOCK TABLE simulation_clock IN SHARE ROW EXCLUSIVE MODE")
        stmt = dialect_insert(db, clock).values(mode=mode, origin=start)
        db.execute(stmt.on_conflict_do_nothing())
        states = db.execute(select(clock).with_for_update()).mappings().all()
        if len(states) != 1 or (origin and origin != states[0].origin):
            raise ValueError("请使用独立副本")
        state = states[0]
        end = state.through or state.origin - timedelta(days=180)
        from app.services.simulated_prices import settle_day, still_waiting
        if end < target and mode == "accelerated" and still_waiting(db, state):
            return end
        while end < target:
            end += timedelta(days=1)
            rows = list(daily(end, state.origin))
            settle_day(db, end, rows)
            db.execute(insert(StoreDaily), rows)
            if mode == "accelerated" and decision_at and end >= state.origin:
                decision = decision_at(db, end)
                if decision:
                    db.execute(update(clock).values(decision=decision))
                    break
        db.execute(update(clock).values(through=end))
        return end


def comparison(db, end, days, sku="", *, columns=("orders", "visitors")):
    """只返回经营表可见事实。缺一个 SKU 日也不把缺数当零或换期。"""
    products = [item for item in CATALOG if not sku or item.lower() == sku.lower()]
    if not products:
        return {}
    start = end - timedelta(days=2 * days - 1)
    rows = db.scalars(select(StoreDaily).where(
        StoreDaily.store == STORE, StoreDaily.day.between(start, end), StoreDaily.sku.in_(products)))
    index = {(row.day, row.sku): row for row in rows}
    metric = columns[0]

    def period(first):
        gaps = {}
        totals = {}
        for item in products:
            series = []
            for offset in range(days):
                day = first + timedelta(days=offset)
                row = index.get((day, item))
                if row is None or any(getattr(row, key) is None for key in columns):
                    gaps[day.isoformat()] = gaps.get(day.isoformat(), 0) + 1
                else:
                    series.append(row)
            if len(series) == days:
                totals[item] = {key: sum(getattr(row, key) for row in series) for key in columns}
        expected = days * len(products)
        info = dict(start=first, end=first + timedelta(days=days - 1),
                    expected_sku_days=expected, complete_sku_days=expected - sum(gaps.values()),
                    missing_or_incomplete_by_date=gaps)
        if not gaps:
            info.update({key: sum(t[key] for t in totals.values()) for key in columns})
        return info, totals

    previous, old = period(start)
    current, new = period(start + timedelta(days=days))
    changes = []
    for item in sorted(old.keys() & new.keys()):
        changes.append(dict(sku=item, previous=old[item], current=new[item],
                            delta=new[item][metric] - old[item][metric]))
    changes.sort(key=lambda x: -abs(x["delta"]))
    return dict(source=STORE, current=current, previous=previous, metric=metric, largest_changes=changes[:5])
