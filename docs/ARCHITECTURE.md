# 工作台架构

从项目根目录运行 uv。Python 3.12 的源码包位于 backend/src/youzi_quant，前端构建到 backend/static。配置路径由 config.py 统一解析。部署与开发命令见 [README](../README.md)。

- frontend/vite.config.ts 管理开发代理和构建输出。后端统一通过 app.main:app 启动。开发模式单进程热重载，正式模式可用 WEB_CONCURRENCY 配置多个进程。共享同一数据目录的进程通过 scheduler.lock 选出一个调度进程，jobs.lock 保护后台任务和中断恢复，market.lock 串行访问行情库。
- main 创建 FastAPI 实例，为路由注入 Lab、Archive 和样例路径。接口层校验输入，Lab 串行执行有副作用的操作，Repository 管理 SQLite 事务和行情批次。Archive 仅查询冻结研究信号和历史日线。
- 收盘信号只接收截至信号日的行情。按行情内容生成批次标识，行情写入 DuckDB 后再发布 SQLite 元数据。入选及排除明细按批次保存，原归档缺少排除明细时按原批次复核，候选不一致则停止导出。次日、3 日和 5 日走势单独存放，不进入筛选。
- FastAPI 生命周期内启动一个异步调度循环，启动时立即检查，上一轮完成后等待 30 秒再检查。自动任务和手动操作共用同一把锁，设置和重试截止时间保存在 SQLite。上次检查时间保存在当前进程内，供页面读取。后端关闭后停止调度。
- 个人设置存放于本机 SQLite 的 price_plans。个人名单以批次和设置作为缓存键，从同批日线复算，不改变原始归档。本金不进入导出明细。收盘价用整数分核对。
- 沪深增量由后端调用独立 BaoStock 采集进程，原始响应缓存在 data/increment/raw，逐日校验后在 data/increment/daily.sqlite 的单一事务内发布状态、价格和复权记录。读取时与只读 DuckDB 快照衔接，遇缺口不跨日拼接。已发布的日期不主动刷新修订。该增量只支持选股、查图，暂不作为资金回测的完整数据。
- 基线代码保留在 research/baseline，部分模块导入即写文件。网页只在独立子进程运行 verify_baseline.py，由它在临时目录复算。插件验证与日常依赖隔离。
