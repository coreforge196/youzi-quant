"""仅提供离线急涨与连板复核数据，不向委托服务发送名单。"""
import json
import os
from pathlib import Path
import subprocess
import sys

from youzi_quant.config import ROOT
from youzi_quant.repositories.increment import active_rows


def read_early(root: Path, *, timing: bool = True) -> dict | None:
    """将当日观察与历史复核隔离，禁止向客户端输出未来标签或训练权重。"""
    version = "timing-20" if timing else "anticipate-19"
    try:
        data = json.loads((root / f"{version}.json").read_bytes())
        if data["revision"] != version or len(data["results"]) != (32 if timing else 16):
            return None
        end = data["end"]
        if any(not row["day"] < row["first"] < row["end"] <= end for row in data["examples"]):
            return None
        if any(row["day"] >= end for row in data["recent"]):
            return None
        if len(data["current"]) > 1 or any(row["day"] != end for row in data["current"]):
            return None
        pick = ("day","code","price","score","threshold","change","r5","multiple","drivers","limit")
        result = {key:data[key] for key in ("end","total","scored","qualified","examples","results")}
        result["current"] = [{k:row[k] for k in pick} for row in active_rows(root,data["current"])]
        leaders = data.get("leader",[])
        if len(leaders)>1 or any(row["day"]!=end for row in leaders):
            return None
        result["leader"] = [{k:row[k] for k in pick} for row in active_rows(root,leaders)]
        result["recent"] = [{k:row[k] for k in ("day","code","price","state")} for row in data["recent"]]
        return result
    except (TypeError,KeyError,OSError,ValueError):
        return None


def refresh_timing(root: Path, cutoff: str) -> str:
    """只为已初始化的启动研究跟进新核验日，使用独立进程释放矩阵内存。"""
    if not (root/"timing-20.json").is_file():
        return ""
    prior = read_early(root)
    if prior is None:
        raise ValueError("启动研究摘要损坏，请核对研究归档")
    if prior["end"] >= cutoff:
        return ""
    script = ROOT/"research"/"experiments_v3"/"timing.py"
    subprocess.run([sys.executable,"-X","utf8",str(script),"--refresh"],
                   env={**os.environ,"YOUZI_DATA_DIR":str(root.resolve())},cwd=ROOT,
                   timeout=1200,check=True)
    current = read_early(root)
    if current is None or current["end"] != cutoff:
        raise ValueError("启动研究截止日与核验日不一致")
    return f" · 启动前观察已更新至 {cutoff}"


def read_first_board(root: Path) -> dict | None:
    """只暴露首板实验的复核摘要，不提供模型权重或模拟账户明细。"""
    try:
        data = json.loads((root / "first-board-18.json").read_bytes())
        if data["revision"] != "first-board-18" or len(data["results"]) != 16:
            return None
        if any(row and not row["day"] < row["end"] <= data["end"]
               for example in data["examples"] for row in (example["latest"], example["longest"])):
            return None
        return {k:data[k] for k in ("end", "examples", "results", "qualified", "total", "counts")}
    except (TypeError,KeyError,OSError,ValueError):
        return None


def read(root: Path) -> dict | None:
    """限制公开字段，当前观察不带未来路径，历史案例必须已经到期。"""
    path = root/"burst-17.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_bytes())
        if data["revision"]!="burst-17" or len(data["results"])!=32:
            return None
        metrics = ("target","key","start","end","stress","total","win","annual","drawdown",
                   "signals","n","hits","rate","allowed","captured","closed","floor","goal")
        history = ("day","code","price","multiple","allowed","closed","hit","caps","peak","end")
        current = ("code","price","sector","change","multiple","r5","score","threshold")
        result = {k:data[k] for k in ("end","total","weeks","qualified")}
        result["results"] = [{k:r[k] for k in metrics} for r in data["results"]]
        result["current"],result["cases"] = {},{}
        for target in ("jump","chain"):
            rows = data["cases"][target]
            if any(not r["day"]<r["end"]<=data["end"] for r in rows):
                return None
            result["cases"][target] = [
                dict({k:r[k] for k in history},entry=r.get("entry"),exit=r.get("exit"),net=r.get("net"))
                for r in rows
            ]
            result["current"][target] = [{k:r[k] for k in current} for r in active_rows(root,data["current"][target])]
        return result
    except (TypeError,KeyError,OSError,ValueError):
        return None
