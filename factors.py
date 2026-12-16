"""Features at the signal close. Built-in TreeSHAP-style additive attributions via pred_contrib."""
from pathlib import Path
import csv,statistics as st
import engine as e
ROOT=e.ROOT
days=[a['d'] for a in e.cal];idx={d:i for i,d in enumerate(days)}
def lag_pct(i,key):
    t=float(e.cal[i][key] or 0)
    sample=[float(x[key] or 0) for x in e.cal[max(0,i-60):i]]
    return sum((v<t)+.5*(v==t) for v in sample)/len(sample) if sample else .5
state={}
for i,a in enumerate(e.cal):
    score=(lag_pct(i,'up_share')+lag_pct(i,'prev_zt')+1-lag_pct(i,'broken')+lag_pct(i,'up_count'))/4
    old=st.mean([state[d]['score'] for d in days[max(0,i-3):i]]) if i else .5
    label=('冷' if score<.30 else '热' if score>=.70 else '修复' if score-old>=.15 else '降温' if score-old<=-.15 else '中性')
    state[days[i]]=dict(day=days[i],score=score,delta=score-old,state=label)
signals=[r for r in e.read('signals.csv.gz') if r['model']=='X']
def target(r):
    i=idx[r['d']];c=r['c']
    if i+2>=len(days):return None
    b=e.tape.get((days[i+1],c))
    if not b or not b[3] or b[4] or min(b[0],b[2],b[5])<=0:return None
    pc=round(100*b[2])
    if not (pc*9+5)//10<round(b[0]*100)<(pc*11+5)//10:return None
    v=b[1]/b[0]
    for j in range(i+2,len(days)):
        a=e.tape.get((days[j],c))
        if not a: return None
        if a[3] and min(a[2],a[1],a[5])>0:
            v*=a[1]/a[2]
            if round(a[1]*100)>(round(a[2]*100)*(95 if a[4] else 90)+50)//100:
                return days[j],100*(v*(1-.0013)/(1+.0008)-1)
    return None
def build():
    import lightgbm as lgb,numpy as np,pandas as pd
    print('lightgbm',lgb.__version__)
    obs=[]
    for r in signals:
        d=r['d'];s=e.cal[idx[d]]
        x={k:float(r[k]) for k in ['r','r5','r10','avg','amount','sector_pct','n','rank','close']}
        x.update({k:float(s[k] or 0) for k in ['up_share','m5','prev_zt','broken','up_count']})
        x.update(score=state[d]['score'],delta=state[d]['delta'],ratio=x['amount']/x['avg'])
        feat=list(x)
        end,ret=target(r) or ('9999',None)
        obs.append(dict(day=d,code=r['c'],end=end,net=ret,**x))
    tbl=pd.DataFrame(obs);preds=[];ranks=[];explain=[]
    for year in [2024,2025,2026]:
        tr=tbl.loc[(tbl.end<str(year))&tbl.net.notna()].copy()
        te=tbl.loc[tbl.day.str.startswith(str(year))].copy()
        assert tr.end.max()<te.day.min()
        model=lgb.LGBMRegressor(n_estimators=65,learning_rate=.035,num_leaves=7,min_child_samples=90,
              reg_lambda=8,deterministic=True,force_col_wise=True,verbosity=-1,n_jobs=2,random_state=42)
        model.fit(tr[feat],tr.net.clip(-15,15))
        te['pred']=model.predict(te[feat])
        sv=model.booster_.predict(te[feat],pred_contrib=True,num_threads=2)
        assert np.max(np.abs(sv.sum(axis=1)-te.pred.values))<1e-6
        for i,f in enumerate(feat):ranks.append(dict(year=year,feature=f,abs_mean=np.abs(sv[:,i]).mean(),train=len(tr),last_label=tr.end.max(),test=len(te)))
        for j,row in enumerate(te.itertuples()):
            explain.append(dict(day=row.day,code=row.code,base=sv[j,-1],**dict(zip(feat,sv[j,:-1]))))
        preds.extend(te[['day','code','pred','end','net']].to_dict('records'))
    e.write('tree_shap.csv',ranks);e.write('contributions.csv',explain)
    df=pd.DataFrame(preds)
    df.to_csv(ROOT/'inputs'/'predictions.csv',index=False)
    for y,df1 in df.groupby(df.day.str[:4]):
        print(y,df1[['net','pred']].corr('spearman').iloc[0,1])
if __name__=='__main__':build()
