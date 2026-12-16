# YouziQuant

[个人版开发路线](ROADMAP.md) · [开源项目选型与验证](OPEN_SOURCE.md) · [任务清单](TASKS.md) · [进度](PROGRESS.md)

面向 Windows 的 A 股收盘选股与策略研究工具。使用 FastAPI、Vue 3、TypeScript、ECharts、DuckDB 和 SQLite。仅用于本地研究，无实盘交易功能。

## 快速启动

1. 准备 Python 3.11 或 3.12（也可使用 uv）和 Node.js 22.12+。首次安装依赖需要联网。
2. 双击根目录的 **启动选股系统.cmd**，浏览器自动打开 [本地工作台](http://127.0.0.1:8765/)。运行期间保留启动窗口。
3. 点击“一键选股”检查可用日期，库内数据过期时先采集。北京时间 18:00 以前忽略当天收盘。点击“采集行情”可单独核对来源，同日已成功下载的日线复用按日缓存。
4. 服务每个工作日 18:30 自动更新并归档，失败后每小时重试，启动时检查最近一期。关闭页面不影响服务，关闭服务或关机期间不会运行。不会为错过的每一天伪造信号。
5. “选股历史”下的“每日归档”按日期展示最近一次公开版 R 结果。“历史复算”使用原研究全市场时点筛选的 R 前三名。两者均显示信号后 1、3、5 个交易日按昨收参考价复合的涨跌，缺失与尚未到期保留为空。原研究业绩不能用于推断当前名单收益。
6. “选股历史 → 历史日线”可独立查询已安装行情库中的股票，输入六位代码与截止日期即可查看 K 线和成交量。完整快照截至 2026-09-24，日常采集仅补充公开版 R 相关证券。

## 本地数据与源码分发

公开仓库名建议为 `youzi-quant`。源码包不含 inputs、library、results、历史样例、离线报告、数据库或凭据。没有研究数据也能启动与采集。请在具备相应数据使用权的环境运行，勿直接上传整个本地文件夹。

- 网页数据保存在 `experiments_v3/web/data`。lab.sqlite 保存操作和信号，market.duckdb 保存各采集批次，research.duckdb 保存独立研究索引。备份时先关闭服务。
- 历史复算依赖项目根目录的 inputs/calendar.csv、signals.csv.gz 和 tape.csv.gz 三个冻结文件。首次启动自动建索引。重建输入请在独立副本中按 BASELINE.md 操作。
- 需要原研究对应的多年完整日线时，在 `experiments_v3/web` 运行 `python download_history.py`。脚本从 [FREE_DATA_v0](https://github.com/noblechang/a-share-data/releases/tag/FREE_DATA_v0) 获取约 1 GB，支持重新运行续传，核对 prepare.py 指定的 SHA-256 后才发布。历史图表截至所选信号日。
- 研究库与每日归档之间的日期缺口仅在取得相应时点数据后补齐。近五日涨停池覆盖不等于全市场，不用今天仍上市的股票反推旧名单。
- 旧版 Windows 定时任务仍只生成独立文件。使用工作台内置定时时无需注册该任务。

## 开发和测试

从项目根目录运行。测试历史研究前需要本地授权切片。

```powershell
python verify_baseline.py
python experiments_v3/screener/test_screen.py
cd experiments_v3/web
uv pip install --python .venv/Scripts/python.exe pytest httpx
.venv/Scripts/python.exe -m pytest -q
cd frontend
npm ci
npm test
npm run build
```

## 旧版收盘选股

先读 [选股使用说明](选股使用说明.md)。双击“一键选股.cmd”联网筛选，双击“开启自动选股.cmd”在 Windows 注册本地任务。附带的 2026-12-15 样例在 experiments_v3/screener/example/。原研究的历史基线和新选股模块各自独立。

## 原研究基线

请在 Codex 打开包含 AGENTS.md 和 verify_baseline.py 的文件夹。直接阅读上轮结果可用浏览器打开 pullback_lab.html。

后续开发先读 PROGRESS.md、HANDOFF.md 和 AGENTS.md，按照 TASKS.md 选择下一项工作。指数分组检验的原方案保留在 HANDOFF.md。

## 在 Windows 本地验证

用 Python 3.11 或 3.12，在项目目录打开 PowerShell 运行下列命令。已配置 python 时也可运行 python verify_baseline.py。

```powershell
py -3 verify_baseline.py
```

脚本使用临时目录，显示 PASS 表示 9 张参考表与基线一致。默认不联网，无需另装 Python 包。重新训练、重新下载数据才使用 BASELINE.md 所列依赖。根目录 run.py 会重写结果，日常开发优先使用隔离验证。

## 文件入口

- AGENTS.md 记录协作约定。
- HANDOFF.md 说明研究进度、样本限制和第三轮首个开发任务。
- BASELINE.md 提供原始数据来源、命令、指标及表格定义。
- library 包含文章索引、摘要和策略知识库。
- inputs 和 results 是上次研究输入切片和结果表。

本地交接包与公开源码的数据范围不同。第三方数据的许可和保密要求应在对外共享前核实。
