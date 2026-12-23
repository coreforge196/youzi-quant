"""实验 19。交易日逐行计算，特征与次日标签分开创建。"""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from first_board_inputs import EXAMPLES
from youzi_quant.config import DATA, BASELINE
from youzi_quant.repositories import rotation_history as history
from youzi_quant.repositories.increment import Increment

FEATURES = ("price","change","r5","r20","amount","multiple","dry","spread","location","gap",
            "ma5","ma20","peak","caps","k","d","j","macd","macd_delta","breadth","limits","industry")


def prices(root: Path) -> dict:
    """使用时点行业分类，价格存为整分，风险、停牌、缺报分别保留。"""
    with (BASELINE/"inputs/calendar.csv").open(encoding="utf-8-sig") as file:
        days = [r["d"] for r in csv.DictReader(file)]
    cutoff = days[-1]
    days.extend(Increment(root/"ashare_pit.duckdb").verified_days(cutoff))
    with history.source(root, days, cutoff) as db:
        days = history.historical_days(db)+days
        codes = [r[0] for r in db.execute("SELECT DISTINCT c FROM universe ORDER BY c").fetchall()]
        shape = (len(days),len(codes))
        data = dict(days=np.array(days),codes=np.array(codes))
        for key in ("close","prev","high","low","opening","volume","amount","status","industry"):
            dtype = np.float64 if key in ("volume","amount") else np.float32 if key=="industry" else np.int32
            data[key] = np.zeros(shape,dtype=dtype)
        for start in range(1,len(days)+1,350):
            batch = db.execute("""
                WITH p AS (
                    SELECT k,c,cents,prev,round(h*100) AS high,round(l*100) AS low,round(o*100) AS opening,
                           vol,amt, CASE WHEN ok THEN 1 WHEN tr<>1 THEN 2 WHEN st=1 THEN 3 ELSE 4 END AS state,
                           CASE WHEN sector IS NOT NULL THEN avg((cents>prev)::INT)
                           FILTER (WHERE ok) OVER (PARTITION BY k,sector) END AS share
                    FROM universe WHERE k BETWEEN ? AND ?
                )
                SELECT k-1 AS day_id,code_id,cents,prev,high,low,opening,vol,amt,state,share
                FROM p JOIN (SELECT unnest(?) AS c, unnest(?) AS code_id) t USING(c)
            """,[start,start+349,codes,list(range(len(codes)))]).fetchnumpy()
            idx = batch["day_id"],batch["code_id"]
            for key, src in zip(list(data)[2:],list(batch)[2:],strict=True):
                data[key][idx] = np.ma.filled(batch[src], np.nan if key=="industry" else 0)
            print("已读至",days[min(start+348,len(days)-1)],flush=True)
    return data


def eligible(b: dict) -> np.ndarray:
    """21 天连续可比。首板前状态只使用截至 D 的信息。"""
    p,pc = b["close"],b["prev"]
    valid = ((b["status"]==1) & (p>0) & (pc>0) & (b["low"]>0) & (b["low"]<=p)
             & (b["high"]>=p) & (b["opening"]>0) & (b["volume"]>0))
    length = np.zeros_like(p,dtype=np.int16)
    for i in range(len(p)):
        length[i] = valid[i] * (1 + (length[i-1]*(pc[i]==p[i-1]) if i else 0))
    return length


def build(b: dict) -> dict:
    """KDJ、MACD 在断档后重置，连续不足 60 日留空，按日输出全部合格股票。"""
    p,pc,high,low,vol = (b[k] for k in ("close","prev","high","low","volume"))
    length = eligible(b)
    n = p.shape[1]
    fast = slow = dea = macd = np.zeros(n)
    k = d = np.full(n,50.)
    caps = (length>0) & (p==(pc*11+5)//10)
    rows, stamps, symbols = [], [], []
    held_out = np.isin(b["codes"], list(EXAMPLES))
    observed = np.full((len(p), int(held_out.sum()), len(FEATURES)), np.nan, dtype=np.float32)
    for i in range(len(p)):
        fresh = length[i] <= 1
        fast = np.where(fresh,p[i],fast+(p[i]-fast)*2/13)
        slow = np.where(fresh,p[i],slow+(p[i]-slow)*2/27)
        dea = np.where(fresh,0.,dea+(fast-slow-dea)*.2)
        old_macd,macd = macd,2*(fast-slow-dea)
        if i>=8:
            hi = high[i-8:i+1].max(axis=0)
            lo = low[i-8:i+1].min(axis=0)
            rsv = np.where(hi>lo,100.*(p[i]-lo)/np.maximum(hi-lo,1),50.)
            k = np.where(length[i]>=9,(2*k+rsv)/3,50.)
            d = np.where(length[i]>=9,(2*d+k)/3,50.)
        if i<20:
            continue
        ok = ((length[i]>=21) & (p[i]>=100) & (p[i]<=1000) & (b["amount"][i]>=1e7)
              & (p[i]*100<pc[i]*105) & (p[i]*100<=p[i-5]*108))
        j = np.flatnonzero(ok | (held_out & (length[i]>=21)))
        if not j.size:
            continue
        close = p[i,j]
        v = vol[i-9:i+1,j]
        window = p[i-20:i+1,j]
        span = high[i,j]-low[i,j]
        valid = length[i]>0
        x = np.column_stack([
            close/100,close/pc[i,j]-1,close/window[-6]-1,close/window[0]-1,b["amount"][i,j]/1e8,
            v[-1]/v[-6:-1].mean(axis=0),v[-5:].sum(axis=0)/v[:-5].sum(axis=0),span/pc[i,j],
            np.where(span==0,.5,(close-low[i,j])/np.maximum(span,1)),b["opening"][i,j]/pc[i,j]-1,
            close/window[-5:].mean(axis=0)-1,close/window[-20:].mean(axis=0)-1,close/window[:-1].max(axis=0)-1,
            caps[i-19:i+1,j].sum(axis=0), k[j],d[j],3*k[j]-2*d[j],macd[j]/close,(macd[j]-old_macd[j])/close,
            np.full(len(j),(p[i,valid]>pc[i,valid]).mean()),np.full(len(j),caps[i].sum()),b["industry"][i,j]
        ]).astype(np.float32)
        x[length[i,j]<60,14:19] = np.nan
        # 另存池外留出案例的当日指标，仅供解释被排除的原因。
        observed[i, (length[i,held_out]>=21)] = x[held_out[j]]
        x = x[ok[j]]
        j = j[ok[j]]
        rows.append(x)
        stamps.append(np.full(j.size,i,np.int32))
        symbols.append(j.astype(np.int32))
    return dict(x=np.vstack(rows), t=np.concatenate(stamps), c=np.concatenate(symbols), observed=observed)


def labels(b: dict, t: np.ndarray, c: np.ndarray) -> dict:
    """仅用于训练成熟标签和事后复核。信号池和评分输入绝不按未来能否交易筛选。"""
    price = b["close"][t,c]
    known = t+2 < len(b["days"])
    flags = []
    for offset in (1,2):
        idx = np.minimum(t+offset,len(b["days"])-1),c
        last = b["close"][idx]
        cap = (price*11+5)//10
        floor = (price*9+5)//10
        known &= ((b["status"][idx]==1) & (price==b["prev"][idx]) & (last>=floor) & (last<=cap))
        if offset==1:
            opening = b["opening"][idx]
            buy = ((opening>=100) & (opening<=1000) & (opening>floor) & (opening<cap)
                   & (opening<price*103//100))
        flags.append(last==cap)
        price = last
    return dict(known=known,first=flags[0]&known,chain=flags[0]&flags[1]&known,buy=buy&known)


def prepare(root: Path, *, cache: bool = True) -> dict:
    """构建当日截面。日常刷新只在内存中计算，保留实验 19 的冻结输入。"""
    data = prices(root)
    pool = build(data)
    targets = labels(data,pool["t"],pool["c"])
    print("总数",len(pool["t"]),flush=True)
    raw = {**pool, **targets, **{k:data[k] for k in ("days","codes","close","prev","opening","status","amount","high","low")}}
    if not cache:
        return raw
    with TemporaryDirectory(dir=root) as temp:
        output = Path(temp)/"anticipate-19.npz"
        np.savez(output,**raw)
        output.replace(root/output.name)
    return raw


if __name__ == "__main__":
    prepare(DATA)
