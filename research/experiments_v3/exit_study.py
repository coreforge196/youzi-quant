"""实验 16。复用冻结信号，比较不同退出方式和风险预算。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from account_return import summarize
from exit_inputs import extract
from youzi_quant.config import DATA
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services.daily_target import measure
from youzi_quant.services.short_portfolio import AccountRules, replay

NAMES = dict(joint="首次回踩双模型", probe="首次回踩双模型试仓",
             flow="缩量与承接", public="社区量价条件")
MODES = dict(fixed="五日到期", trailing="动态退出", size="动态仓位",
             both="双动态", target5="止盈 5% / 止损 3%", target6="止盈 6% / 止损 3%")
REFERENCE = {"probe":"joint_probe","joint":"joint","flow":"flow"}


def rules(mode: str) -> AccountRules:
    """拆分仓位与退出，除专门的仓位组外均采用相同初始预算。"""
    extend = mode in ("trailing","both")
    target = {"target5":5,"target6":6}.get(mode)
    return AccountRules(limit=103, dynamic=extend or target is not None,
                        extend_winners=extend, adaptive_size=mode in ("size","both"),
                        take_profit=target)


def shortlist(rows: list[dict]) -> list[str]:
    """按同源模型去重，先看最弱一段的压力年化，最多三个。"""
    ranked = []
    for key in sorted({r["key"] for r in rows if r["source"] != "public"}):
        group = [r for r in rows if r["key"]==key]
        checks = {(r["start"][:4],r["stress"]) for r in group}
        if checks != {("2017",False),("2017",True),("2024",False),("2024",True)}:
            continue
        if len(group)!=4 or any(r["total"]<=0 or r["closed"]<60 for r in group):
            continue
        pressure = [r for r in group if r["stress"]]
        worst = min(r["annual"] for r in pressure)
        recent = max(pressure,key=lambda r:r["start"])
        family = "ema" if recent["source"] in ("joint","probe") else recent["source"]
        ranked.append((-worst,-recent["drawdown"],key,family))
    chosen = {}
    for _,_,key,family in sorted(ranked):
        chosen.setdefault(family,key)
    return list(chosen.values())[:3]


def study(root: Path, raw: dict) -> dict:
    """先对账再比较，避免无意改变原组的撮合口径。"""
    refs = {}
    for path in ("ema-14.json","launch-15.json"):
        prior = json.loads((root/path).read_bytes())
        if prior["end"] != raw["days"][-1]:
            raise ValueError("基准日期变化，请重建输入")
        for row, journal in zip(prior["results"],prior["journals"],strict=True):
            refs[row["key"],row["start"],row["stress"]] = (row,journal)
    tape = {(d,c):tuple(bar) for d,c,*bar in raw["quotes"]}
    results, journals, ledgers = [], [], []
    for source, orders in raw["orders"].items():
        end = raw["cutoff"] if source=="public" else raw["days"][-1]
        modes = ("fixed","target5","target6") if source=="public" else MODES
        for first, until in (("2017","2024"),("2024","9999")):
            days = [d for d in raw["days"] if first<=d<until and d<=end]
            weeks = [w for w in raw["market"]["weeks"] if w["days"][-1]<=end]
            for stress in (False,True):
                for mode in modes:
                    run = replay(orders,stress,days,tape,5,account=rules(mode))
                    trades = run["trades"]
                    ledger = run["ledger"]
                    stats = summarize(ledger,trades)
                    if mode=="fixed" and source in REFERENCE:
                        old, frozen = refs[REFERENCE[source],days[0],stress]
                        if abs(stats["balance"]-old["balance"])>.01 or trades!=frozen:
                            raise ValueError(f"{source} 固定组与原账本不符")
                    daily = measure(ledger,{"weeks":weeks}) if first=="2024" else {}
                    annual = 100*((stats["balance"]/stats["opening"])**(242/len(days))-1)
                    year_open = next(r["before"] for r in ledger if r["day"][:4]==days[-1][:4])
                    top = sorted((t["profit"] for t in trades if t["profit"]>0),reverse=True)[:5]
                    results.append(dict(**stats,source=source,key=source+"_"+mode,mode=mode,
                                        year_return=100*(stats["balance"]/year_open-1),
                                        without_five=stats["profit"]-sum(top),
                                        strategy=NAMES[source]+" · "+MODES[mode],stress=stress,
                                        annual=annual,fees=run["fees"],remaining=run["remaining"],
                                        floating=run["floating"],floor=daily.get("floor"),goal=daily.get("goal"),
                                        extended=sum(bool(t.get("extended")) for t in trades),
                                        stops=sum(t.get("reason")=="止损" for t in trades),
                                        trails=sum(t.get("reason")=="跟踪止盈" for t in trades),
                                        targets=sum(t.get("reason")=="固定止盈" for t in trades),
                                        reduced=sum(t.get("divisor")==12 for t in trades),
                                        enlarged=sum(t.get("divisor")==4 for t in trades)))
                    journals.append(trades)
                    ledgers.append(ledger)
    return dict(revision="exit-16",end=raw["days"][-1],cutoff=raw["cutoff"],
                weeks=len(raw["market"]["weeks"]),chosen=shortlist(results),
                orders=raw["orders"],results=results,journals=journals,ledgers=ledgers)


def publish(root: Path, report: dict) -> None:
    """本地压缩归档保留逐笔证据，页面只读取轻量汇总。"""
    archive(root,json.dumps(report,allow_nan=False,ensure_ascii=False).encode(),report["end"])
    launch = json.loads((root/"launch-15.json").read_bytes())
    if launch["end"]!=report["end"] or len(launch["results"])!=36 or len(report["results"])!=84:
        raise ValueError("回放组或截止日期不完整")
    if any(f["last_label"] and f["last_label"]>=f["start"] for f in launch["folds"]):
        raise ValueError("季度标签越过边界")
    summary = {k:report[k] for k in ("revision","end","cutoff","weeks","chosen","results")}
    summary.update(launch=launch["results"],total=launch["total"],quarters=len(launch["folds"]))
    path = root/"exit-16.json"
    if path.exists() and json.loads(path.read_bytes())["end"]>report["end"]:
        raise ValueError("不得用过期回放覆盖")
    with TemporaryDirectory(dir=root) as tmp:
        target = Path(tmp)/path.name
        target.write_text(json.dumps(summary,allow_nan=False,ensure_ascii=False),encoding="utf8")
        target.replace(path)


if __name__ == "__main__":
    publish(DATA,study(DATA,extract(DATA)))
