"""正式首名和启动因子首名的逐年、同日配对归因。不训练或更改阈值。"""
from collections import Counter
import json
import math
from pathlib import Path
from statistics import mean, median

from anticipate import Tape
from desk_replay import quarter, replay_desk
from period_rank import event_labels
from speed_train import DATA, dataset
from strength_goals import calendar_groups
from youzi_quant.services.short_portfolio import CASH


def annual(tape: Tape, days: list[str], plan: dict, reference: float) -> dict:
    """年收益从连续账本取值，不在每年末清仓。"""
    orders = {d:[dict(day=d, code=c, price=int(tape.raw["close"][tape.days[d],tape.codes[c]])/100)]
              for d,c in plan.items()}
    run = replay_desk(days, orders, tape)
    before = CASH
    result = {}
    for first, _, _, end in calendar_groups(run["ledger"],4):
        result[first[:4]] = 100*(end/before-1)
        before = end
    if abs(100*(before/CASH-1)-reference) > 1e-7:
        raise ValueError("首名序列无法复现原账本")
    return result


def stats(delta: list[float]) -> dict:
    """收益差采用百分点，保留平局。"""
    return dict(count=len(delta), won=sum(v>0 for v in delta), lost=sum(v<0 for v in delta),
                tied=sum(v==0 for v in delta), mean=mean(delta) if delta else None,
                median=median(delta) if delta else None)


def pairs(tape: Tape, days: list[str], base: dict, launch: dict) -> dict:
    """同一信号日两个独立空仓账户。未知结局不得按零记账。"""
    if base.keys() != launch.keys():
        raise ValueError("首名信号日不同")
    # 标签函数以原始日线的绝对序号取收盘价。仅截断末尾，不重排起点。
    calendar = list(tape.raw["days"][:tape.days[days[-1]]+1])
    if calendar[tape.days[days[0]]:] != days:
        raise ValueError("配对日历不连续")
    unavailable = Counter()
    both, all_pairs = [], []
    for i, day in enumerate(days):
        if day not in base or base[day] == launch[day]:
            continue
        if i+1 >= len(days):
            unavailable["缺次日"] += 1
            continue
        if quarter(day) != quarter(days[i+1]):
            unavailable["跨季"] += 1
            continue
        signal_index = tape.days[day]
        net = []
        traded = 0
        for plan in (base, launch):
            c = tape.codes[plan[day]]
            end, _, _, log_return = event_labels(tape, calendar, signal_index, c)
            if not math.isfinite(log_return):
                unavailable["未结或持仓行情缺失"] += 1
                break
            if tape.get((days[i+1],plan[day])) is None:
                unavailable["缺开盘日线"] += 1
                break
            traded += int(end > signal_index+1)
            net.append(100*math.expm1(log_return/100))
        if len(net) == 2:
            all_pairs.append(net[1]-net[0])
            if traded == 2:
                both.append(all_pairs[-1])
    return dict(all=stats(all_pairs), both=stats(both), skipped=dict(unavailable))


def audit(root: Path) -> dict:
    """按两个窗口对齐原有信号，核对拆分后没有遗漏的换首名日。"""
    results = json.loads((root/"fill-factors-v1.json").read_bytes())
    tape = Tape(dataset(root))
    days = [d for d in tape.raw["days"].tolist() if d >= "2019"]
    current = results["daily"]
    annuals = {key:annual(tape, days, current[key], results["windows"]["full"][key]["summary"]["total"])
               for key in ("official","start_rank")}
    events = {}
    for name, start, end in (("early","2019","2024"),("recent","2024","2027")):
        window = [d for d in days if start <= d < end]
        events[name] = pairs(tape,window,current["official"],current["start_rank"])
    total = sum(e["all"]["count"]+sum(e["skipped"].values()) for e in events.values())
    if total != results["swaps"]["start_rank"]:
        raise ValueError("不同首名数不一致")
    return dict(years=annuals, pairs=events)


if __name__ == "__main__":
    report = audit(DATA)
    print(json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2))
