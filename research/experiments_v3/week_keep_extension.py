"""固定常规到期日，仅对照第五日强势延期，逐笔回放冻结原仓。"""

import json
from pathlib import Path
from statistics import mean

from anticipate import Tape
from desk_replay import replay_desk, summarize
from holding_rotation import account
from period_rank import WINDOWS
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import finish, frozen, save
from week_keep_study import RESULT
from youzi_quant.services.short_portfolio import check_exit


def no_extension(pos: dict, day: str, _i: int) -> None:
    """仅禁用到期延长，保留原止损和跟踪止盈。"""
    pos["skip_extension"] = True
    check_exit(pos, day)


def compare(tape: Tape, days: list[str], plan: dict, original: dict) -> dict:
    """第五日收盘留存原仓快照，后续结算不回写账户。"""
    positions = []

    def capture(pos: dict, _day: str, i: int) -> None:
        if i == pos["entered"] + 4 and pos["due"] == pos["entered"] + 8:
            positions.append((i, pos.copy()))

    base = replay_desk(days, plan, tape, on_close=capture)
    if (
        base["trades"] != original["trades"]
        or base["ledger"][-1]["nav"] != original["nav"]
    ):
        raise ValueError("原版延期账户变化")
    plain = account(tape, days, plan, set(), False, exit_rule=no_extension)
    run = replay_desk(days, plan, tape, exit_rule=no_extension)
    if any(plain["summary"][k] != value for k, value in summarize(run).items()):
        raise ValueError("禁用延期账户不一致")
    plain["nav"] = run["ledger"][-1]["nav"]
    actual = {t["signal"]: t for t in base["trades"] if t["extended"]}
    changes = []
    for i, pos in positions:
        _, short = finish(tape, days, i, dict(pos, due=i + 1))
        _, long = finish(tape, days, i, pos)
        checked = actual.pop(pos["signal"], None)
        if (long is None) != (checked is None) or (
            long
            and (long["profit"], long["exit"]) != (checked["profit"], checked["exit"])
        ):
            raise ValueError("延期交易未对平")
        if short and long:
            changes.append(long["net"] - short["net"])
    if actual:
        raise ValueError("延期样本未完整捕获")
    gain = summarize(base)["total"] - plain["summary"]["total"]
    return {
        "six": plain,
        "delta": gain,
        "closed": len(changes),
        "pending": len(positions) - len(changes),
        "better": sum(x > 0 for x in changes),
        "worse": sum(x < 0 for x in changes),
        "mean": mean(changes) if changes else None,
        "passed": gain > 0 and len(changes) >= 30 and mean(changes) > 0,
    }


def study(root: Path) -> dict:
    """逐段与主实验的原始账户对账。"""
    ref, tape = frozen(root)
    windows = json.loads((root / RESULT).read_bytes())["windows"]
    report = {}
    for key, begin, end in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if begin <= d < end]
        report[key] = {}
        for name in ("official", "start_rank"):
            picks = ref["daily"][name]
            plan = orders(tape, {d: picks[d] for d in days if d in picks})
            original = windows[key][name]["group"]["original"]
            report[key][name] = compare(tape, days, plan, original)
    return report


if __name__ == "__main__":
    save(
        DATA / "week-keep-extension-v1.json",
        json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
