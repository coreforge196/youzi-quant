# 可选组件验证

2026-12-16 预设。只检验计算兼容性，不产生选股建议，也不寻找更优参数。不得修改第二轮数据、写入网页库或把依赖加入启动脚本。

- 指标组用历史库中 000001、600127 的最近 300 根有效未复权日线，截止 2026-09-24。以直接求均值为对照，MA5/10/20 全窗误差不超过 1e-9。MA、MACD(12,26,9)、RSI(14)、布林带(20,2) 的前 250 根输出在追加 50 根后保持一致，预热空值位置也要一致。另比较同一截止点只取 110 根与取 300 根时 MACD 的差异，仅记录，不设盈利或排名目标。
- 报告组只取 research/baseline/results/ledger.csv 中 period=2024、model=X 的原始日收益率，对照 research/baseline/results/summary.csv 对应 standard 组合。复利、最大回撤及按 242 日年化的夏普与基线保留三位小数后一致。仅在临时目录试生成 HTML，不传远程指数代码。任一失败单列原因，不更换样本。
- 使用 Windows、uv、Python 3.12 和本地授权数据。在项目根目录运行以下命令。只含源码的版本不附带所需数据。

```powershell
uv run --no-project --isolated --python 3.12 --with ta-lib==0.8.4 --with quantstats==0.0.86 --with duckdb==1.4.3 python -X utf8 research/integration_lab/check_components.py
```
