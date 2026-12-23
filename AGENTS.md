# 项目协作约定

每次开始工作先阅读 PROGRESS.md，再阅读交接说明和任务清单。开发完成后同步更新进展、任务与更新记录。

- 用中文交流。目标是用公开文章提炼 A 股短线选股假设，重点研究炒股养家、作手新一等思路。只使用可追溯资料，不以席位推定个人操作，区分作者原意、二手材料与研究者参数。
- 先读 docs/HANDOFF.md，完整口径见 docs/BASELINE.md。环境固定为 uv 和 Python 3.12。用 uv run --project backend --frozen python -X utf8 research/baseline/verify_baseline.py 复核。该命令复制冻结输入、预测和解释结果到临时目录，用 research/baseline 代码重跑，再对比 9 张参考表。它不重新训练 LightGBM。
- research/baseline 下的 inputs、results、library 和 pullback_lab.html 是第二轮基线。应用代码在 backend/src/youzi_quant，前端在 frontend，实验使用 research 下独立目录和独立输出。直接在基线目录运行 run.py 会覆盖同名结果。experiments.py 和部分脚本在导入时会执行计算并写文件，优先使用独立子进程或先隔离目录。
- 收盘信号只能使用当时已公开的信息。回测用信号之后可交易价格，核对风险警示、涨跌停、停牌、整手、成本和退出延迟。训练标签实际退出时间必须早于预测期。明确区分单次事件和有限资金组合。
- 数据快照截至 2026-09-24。已有窗口都已看过。新增实验先写判定条件和对照组，再计算，报告所有预设条件和失败结果。不要把分钟行情当作真实逐笔竞价。报告中的固定数字要与新结果核对。
- 不把密钥写入代码或仓库，不把数据上传公共仓库。当前只做研究和模拟。完成后说明修改的文件、执行的测试、数据局限和下一步。


## 已增加收盘筛选

backend/src/youzi_quant/screening 是独立的公开数据 R 规则模块。说明见 docs/选股使用说明.md，使用 uv run --project backend --frozen python backend/tests/test_screen.py 离线验证。data/screener/example 的数据截止 2026-12-15，原第二轮模型数据仍止于 2026-09-24。不要将 R 筛选名单误作 X、PK 或 COOL 的信号。
