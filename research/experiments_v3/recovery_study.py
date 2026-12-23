"""转强模型、旧版对照、单仓账户及相同日期的捕捉核对。"""

import hashlib
import json
from pathlib import Path

from board_window_study import observable, signals
from board_window_train import event
from coil_study import evaluate
from coil_train import FILE as PRIOR_FILE
from first_board_inputs import EXAMPLES
from period_rank import WINDOWS
from recovery_inputs import GROUPS
from recovery_train import FILE, MODEL
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import REFERENCE, frozen, save

CONTROL = ("official", "start_rank", "coil", "base_positive")
OLD_SCORE = "2630de5d4990560518cc6803bbb731b7b85ae78d2c7ac57800ba4c717bdb49af"
OLD_RUN = "f75653d90bb844b467987f9ad491bcbfee77ef41b9b921ccfd66ed594bc4b934"
RESULT = "recovery-study-v1.json"


def inputs(root: Path) -> tuple[dict, dict, str]:
    """拒绝旧对照被覆盖、模型不匹配或参考股混入。"""
    payload = (root / FILE).read_bytes()
    data = json.loads(payload)
    prior = (root / PRIOR_FILE).read_bytes()
    book = (root / "coil-results-v1.json").read_bytes()
    if (
        hashlib.sha256(prior).hexdigest() != OLD_SCORE
        or hashlib.sha256(book).hexdigest() != OLD_RUN
    ):
        raise ValueError("旧实验输入或账本发生变化")
    if (
        data["source"] != REFERENCE
        or hashlib.sha256((root / MODEL).read_bytes()).hexdigest() != data["digest"]
    ):
        raise ValueError("转强研究模型未通过校验")
    daily = data["daily"]
    daily["coil"] = json.loads(prior)["daily"]["positive"]
    if any(set(picks.values()).intersection(EXAMPLES) for picks in daily.values()):
        raise ValueError("参考股进入本轮账户")
    for k in GROUPS:
        if (
            daily[k].keys() != daily["amount"].keys()
            or not daily[k + "_positive"].items() <= daily[k].items()
        ):
            raise ValueError("无门槛账户日期或正分账户未对齐")
    return daily, json.loads(book)["windows"], hashlib.sha256(payload).hexdigest()


def common(records: dict, calendar: dict, last: int) -> dict:
    """按四种无门槛模型共同可验证的日期配对，不能删去未买入的信号。"""
    comparable = [
        d
        for d in records["base"]
        if all(observable(records[k][d], last - calendar[d]) for k in GROUPS)
    ]
    result = {}
    for k in GROUPS:
        stats = signals([records[k][d] for d in comparable])
        stats["added"] = sum(
            records[k][d]["caught"] and not records["base"][d]["caught"]
            for d in comparable
        )
        stats["lost"] = sum(
            records["base"][d]["caught"] and not records[k][d]["caught"]
            for d in comparable
        )
        result[k] = stats
    return result


def judge(group: dict, paired: dict) -> list[str]:
    """收益严格提升，胜率与回撤不变差，并且通过压力与捕捉检验。"""
    failed = []
    s = group["joint_positive"]["summary"]
    if s["closed"] < 30:
        failed.append("交易数")
    for key, title in (("total", "收益"), ("win", "胜率"), ("drawdown", "回撤")):
        others = [group[k]["summary"][key] for k in CONTROL]
        if (
            s[key] is None
            or None in others
            or s[key] < max(others)
            or (key == "total" and s[key] == max(others))
        ):
            failed.append(title)
    if s["stress"] <= 0:
        failed.append("加费")
    if s["trimmed"] <= 0:
        failed.append("去三笔")
    if paired["joint"]["caught"] <= paired["base"]["caught"]:
        failed.append("独立捕捉")
    return failed


def study(root: Path) -> dict:
    """各窗口分别从空仓开始，原策略与上次标准账本逐项对账。"""
    daily, prior, digest = inputs(root)
    ref, tape = frozen(root)
    daily.update({k: ref["daily"][k] for k in CONTROL[:2]})
    calendar = tape.raw["days"].tolist()
    windows = {}
    for window, start, end in (
        *WINDOWS,
        *[(str(y), str(y), str(y + 1)) for y in range(2019, 2027)],
    ):
        days = [d for d in calendar if start <= d < end]
        group = {}
        records = {}
        for name, picks in daily.items():
            if window.isdigit() and name not in ("base_positive", "joint_positive"):
                continue
            plan = orders(tape, {d: picks[d] for d in days if d in picks})
            observations = {}
            for d in plan:
                offset, bought, caught = event(tape, tape.days[d], tape.codes[picks[d]])
                observations[d] = {"offset": offset, "bought": bought, "caught": caught}
            records[name] = observations
            result = evaluate(tape, days, plan, observations, False)
            if name in ("official", "start_rank", "coil"):
                old = prior[window]["positive" if name == "coil" else name]
                if result != old:
                    raise ValueError(f"原账户不一致 {name} {window}")
            group[name] = result
        entry = {"group": group}
        if not window.isdigit():
            paired = common(records, tape.days, tape.days[days[-1]])
            entry.update(paired=paired, failed=judge(group, paired))
            print(window, entry["failed"], flush=True)
        windows[window] = entry
    return {"source": digest, "windows": windows}


if __name__ == "__main__":
    save(
        DATA / RESULT,
        json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
