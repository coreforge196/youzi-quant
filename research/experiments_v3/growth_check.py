"""实验 21 追加核验。只重放冻结名单，不再次选择模型或阈值。"""
from dataclasses import replace
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from anticipate import Tape
from first_board import RULES
from net_growth_study import metrics
from youzi_quant.config import DATA
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services.short_portfolio import AccountRules, replay


def paired(days: list, tape: Tape, picks: dict, *, account: AccountRules | None = None) -> dict:
    """逐次空仓买入，成交后未成熟的任一侧都会使该日期退出配对。"""
    rules = account if account is not None else replace(RULES, write_off_missing=True)
    window = 10 if rules.extend_winners else 7
    rows = []
    for i,day in enumerate(days[:-1]):
        if day not in picks["joint"]:
            continue
        pair = []
        for key in ("joint","matched"):
            row = picks[key][day][0]
            run = replay({day:[row]}, False, days[i:i+window], tape, 5, account=rules)
            if run["remaining"]:
                run = replay({day:[row]},False,days[i:],tape,5,account=rules)
            if run["remaining"]:
                break
            pair.append(run["trades"][0]["net"] if run["trades"] else 0.)
        if len(pair)==2:
            rows.append([day,*pair])
    values = np.asarray([row[1:] for row in rows])
    diff = values[:,1]-values[:,0]
    return dict(rows=rows,mean=values.mean(axis=0).tolist(),better=int((diff>0).sum()),
                worse=int((diff<0).sum()),same=int((diff==0).sum()))


def check(root: Path) -> dict:
    ref = json.loads((root/"growth-21.json").read_bytes())
    digest, end = ref["digest"],ref["end"]
    payload = gzip.decompress((root/"training-history"/f"{end}-{digest}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest()!=digest:
        raise ValueError("账本摘要错误")
    study = json.loads(payload)
    picks = study["plans"]
    if picks["joint"].keys()!=picks["matched"].keys():
        raise ValueError("信号日不匹配")
    with np.load(root/"anticipate-19.npz",allow_pickle=False) as src:
        raw = {k:src[k] for k in ("days","codes","status","close","opening","prev","amount")}
    tape = Tape(raw)
    rules = replace(RULES,write_off_missing=True)
    results, pairs = [],{}
    for first,stop in (("2017","2024"),("2024","9999")):
        days = [str(d) for d in raw["days"] if first<=d<stop and d<=end]
        signals = [d for d in days if d in picks["joint"]]
        for key in ("joint","matched"):
            for stress in (False,True):
                paths = []
                for skip in range(6):
                    orders = {d:picks[key][d] for d in signals[skip:]}
                    run = replay(orders,stress,days,tape,5,account=rules)
                    paths.append(metrics(run)["total"])
                old = next(r for r in study["results"] if r["key"]==key and r["stress"]==stress
                           and r["hold"]==5 and r["start"]==days[0])
                if abs(paths[0]-old["total"])>1e-7:
                    raise ValueError("原始回放不一致")
                results.append(dict(first=first,key=key,stress=stress,paths=paths))
        pairs[first] = paired(days,tape,picks)
    return dict(source=digest,end=end,results=results,pairs=pairs)


if __name__=="__main__":
    body = check(DATA)
    payload = json.dumps(body,allow_nan=False).encode()
    archive(DATA,payload,body["end"])
    for part in body["pairs"].values():
        part["count"] = len(part.pop("rows"))
    body["digest"] = hashlib.sha256(payload).hexdigest()
    with TemporaryDirectory(dir=DATA) as tmp:
        path = Path(tmp)/"growth-check-21.json"
        path.write_text(json.dumps(body,allow_nan=False),encoding="utf8")
        path.replace(DATA/path.name)
    print(body["digest"])
