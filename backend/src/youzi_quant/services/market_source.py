"""在独立进程中读取 BaoStock，保存原始字段以便断点续传和复查。"""
import datetime as dt
import json
from pathlib import Path
import socket
import sys
import time

from youzi_quant.screening.quotes import CN, save


def refresh_index(folder: Path, bs, end: str) -> None:
    """同步复盘用的上证日线，断链或旧结果不覆盖本地有效文件。"""
    path = folder.parent / "sh000001.json"
    fields = "date,code,close,preclose"
    start = "2026-09-24"
    data = bs.query_history_k_data_plus("sh.000001", fields, start_date=start,
                                        end_date=end, frequency="d", adjustflag="3")
    rows = []
    while data.error_code == "0" and data.next():
        rows.append(data.get_row_data())
    if data.error_code != "0" or not rows or rows[0][0] != start or rows[-1][0] != end:
        raise ValueError("指数日历起止异常")
    if path.exists():
        old = json.loads(path.read_bytes())["rows"]
        if rows[:len(old)] != old:
            raise ValueError("指数历史发生变化")
    if any(b[0]<=a[0] or b[1]!="sh.000001" or float(b[3])!=float(a[2]) or float(b[2])<=0
           for a,b in zip(rows,rows[1:])):
        raise ValueError("指数昨收未衔接")
    save(path, json.dumps(dict(source="BaoStock", received=dt.datetime.now(CN).isoformat(), rows=rows)))


def fetch(folder: Path, first: dt.date, end: dt.date) -> None:
    """优先取得最新交易日。完整性校验和发布由父进程负责。"""
    import baostock as bs

    def query(path: Path, function, *args, allow_empty: bool = False) -> list:
        if path.exists():
            return json.loads(path.read_text("utf8"))["rows"]
        print("进度 " + path.stem, flush=True)
        response = function(*args)
        rows = []
        while response.error_code == "0" and response.next():
            rows.append(response.get_row_data())
        if response.error_code != "0" or not response.fields or (not rows and not allow_empty):
            raise ValueError(f"数据源未返回有效结果 {path.stem}（{response.error_code}）")
        payload = {"fields": response.fields, "rows": rows,
                   "received": dt.datetime.now(CN).isoformat(timespec="seconds")}
        save(path, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        time.sleep(0.4)
        return rows

    socket.setdefaulttimeout(90)
    if bs.login().error_code != "0":
        raise ValueError("无法连接 BaoStock")
    try:
        calendar = query(folder / f"calendar-{first}-{end}.json", bs.query_trade_dates,
                         first.isoformat(), end.isoformat())
        expected = [(first + dt.timedelta(days=n)).isoformat() for n in range((end-first).days+1)]
        if [d for d, _ in calendar] != expected:
            raise ValueError("交易日历日期不完整")
        sessions = [day for day, trading in calendar if trading == "1"]
        if not sessions:
            return
        query(folder / f"master-{sessions[-1]}.json", bs.query_stock_basic)
        print("核验 数据清单", flush=True)
        for day in reversed(sessions):
            bars = folder / f"bars-{day}.json"
            factors = folder / f"factors-{day}.json"
            if bars.is_file() and factors.is_file():
                continue
            query(bars, bs.query_daily_history_k_AStock, day)
            query(factors, bs.query_daily_adjust_factor, day, allow_empty=True)
            print("核验 " + day, flush=True)
        try:
            refresh_index(folder, bs, sessions[-1])
        except Exception:
            print("进度 上证指数未更新，缺少指数的周不参与强行情检验", flush=True)
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    else:
        bs.logout()


if __name__ == "__main__":
    fetch(Path(sys.argv[1]), dt.date.fromisoformat(sys.argv[2]), dt.date.fromisoformat(sys.argv[3]))
