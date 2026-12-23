"""Link the original summaries to derived tests, with simplified query tables."""
import sqlite3,csv
from pathlib import Path
root=Path(__file__).parent
entries=[
('情绪','S03 S04 S06','观察市场反馈对热门股回调的影响','NV EQ COOL','情绪分数与前三日比较，降温为看过分组后的研究方向','states.csv / cool_sensitivity.csv','跨期表现减弱，不作为已验证交易规则'),
('竞价','S06','检验回调后开盘表现','高开且09:30放量','高开且成交额倍数至少1.5，09:32买入','minutes_detail.csv / gap_check.csv','首条分钟行情仅作代理，未接入真实竞价委托'),
('分时','S06','等待看见强势后能否获利','09:32 09:36','分钟收盘高于开盘后，用后一条记录开盘交易','groups.csv','只有三年各自6月，三时点共同有效样本'),
('题材','S03 S06 S09','热门方向是否有同类个股呼应','TM TH TC TK','由过去5日标签找最近3日另有至少2只同标签股票','theme.csv / archive.csv','复盘标签可能事后编辑，覆盖仅2026年部分时段'),
('择时与选股','S03 S06','以同一批回调候选分离择时与挑股','PK POS ONE AI','模型预测正数的只数决定每日名额，比较原排序和模型直接选','summary.csv / pairs.csv / tree_shap.csv','机器学习、阈值和交易细节均为研究者设计')]
with sqlite3.connect(root/'library'/'knowledge.sqlite') as db:
    db.execute('CREATE TABLE IF NOT EXISTS research_v2 (topic text primary key, inspiration text, question text, models text, definition text, evidence text, caveat text)')
    db.executemany('INSERT OR REPLACE INTO research_v2 VALUES (?,?,?,?,?,?,?)',entries)
    for name in ['summary','groups','pairs','exploratory','cool_sensitivity','tree_shap','gap_check']:
        with open(root/'results'/(name+'.csv'),encoding='utf-8-sig') as f:
            keys,*rows=list(csv.reader(f))
        db.execute('DROP TABLE IF EXISTS v2_'+name)
        db.execute('CREATE TABLE v2_'+name+' ('+','.join('"'+x+'" text' for x in keys)+')')
        db.executemany('INSERT INTO v2_'+name+' VALUES ('+','.join('?' for _ in keys)+')',rows)
    assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
    assert db.execute('select count(*) from sources').fetchone()[0]==22
with (root/'library'/'research_v2.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow('研究主题 参考线索 检验问题 分组 定义 数据表 局限'.split());w.writerows(entries)
