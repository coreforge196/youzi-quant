# YouziQuant 开源项目选型

2026-12-17 新增[盘中选股专项对照](盘中选股差距分析.md)。本次重点是 RQAlpha 交易时段调度、a-stock-platform 两阶段扫描、VeighNa 行情记录、stock_monitor 去重、stock_selection 分钟核验与 Freqtrade 未来数据检查。只对照公开源码和文档，未引入依赖。下文保留前一次的选型与实测记录。

核对日期 2026-12-16。面向个人 Windows 本机研究。以能否缩短每天选股和复盘的操作、能否离线重跑、能否沿用本项目成交口径为选择依据。下文链接指向项目上游分支，正式引入时锁定发行版本和许可证副本。执行顺序见 [开发路线](../ROADMAP.md)。

## 可以先用的组件

| 项目和依据 | 具体用途 | 本项目接法与限制 |
| --- | --- | --- |
| [TA-Lib Python](https://github.com/TA-Lib/ta-lib-python#readme) · [BSD-2-Clause](https://github.com/TA-Lib/ta-lib-python/blob/master/LICENSE) | 均线、MACD、RSI、布林带，后续可加 ATR | 首选指标计算候选。按证券和时间升序输入连续数组，用同一后端生成图表、条件判断和回测所需的值。先提供可选安装，未安装时保留原均线和 R 筛选。核对底层 C 库及打包文件许可。 |
| [QuantStats 报告接口](https://github.com/ranaroussi/quantstats/blob/main/quantstats/reports.py#L206) · [Apache-2.0](https://github.com/ranaroussi/quantstats/blob/main/LICENSE.txt) | 组合绩效核对、可保存的 HTML 报告 | 输入扣费后每日净值收益率，保留空仓日，基准从本地指数读取。复核旧表时显式传 242 个年化交易日。逐笔胜率、资金占用和跳过原因仍以本地账本为准。先做独立导出，主服务保持轻量。 |
| [AKShare 涨跌停接口](https://github.com/akfamily/akshare/blob/main/akshare/stock/quote/stock_ztb_em.py) · [MIT](https://github.com/akfamily/akshare/blob/main/LICENSE) | 炸板、跌停、昨日涨停等盘后事件，补充市场情绪 | 先做独立适配试验。上游炸板及跌停方法按当前日期减 30 个自然日拦截旧请求，异常文字却写交易日。尽早按日留存，不承诺历史全量。与现有东方财富请求同源，不能算独立核验。 |

**实测和未测的边界**。前两项已在隔离环境运行，均未加入工作台启动依赖。AKShare 只核过源码，接入前需要在多个交易日核对返回日期、单位、空表、重复、覆盖范围、限流和数据使用条件。代码许可不等同于行情再分发许可。

## 值得借鉴的功能

| 项目和依据 | 值得做的功能 | 取舍 |
| --- | --- | --- |
| [Stock_selection_system](https://github.com/Ten2016/Stock_selection_system#readme) · [MIT](https://github.com/Ten2016/Stock_selection_system/blob/main/LICENSE) | 买入和卖出条件分开配置、单股回放、多股结果分布 | 最接近个人使用场景。借鉴从名单进回测的操作。其说明采用下一交易日收盘撮合，本项目冻结引擎按次日开盘判断。比较时必须对齐时间点。多只股票单独回测的均值不能当成组合收益。 |
| [tickflow-stock-panel](https://github.com/zixuliubu/tickflow-stock-panel#readme) · [许可文件](https://github.com/zixuliubu/tickflow-stock-panel/blob/main/LICENSE) | 自选分组、指标试算、策略版本、触发记录、板块轮动 | 先实现手动标注和按日变化。暂缓分钟轮询、外部推送和自动生成代码。许可文件标为 MIT，说明页又列出商业限制，未澄清前仅参考交互。 |
| [MyTT 指标公式](https://github.com/mpquant/MyTT/blob/main/MyTT.py#L144-L157) · [项目说明](https://github.com/mpquant/MyTT#readme) | 国内常见 MACD 柱倍数、KDJ 平滑与 RSI 参数对照 | 项目说明有 GPL 标识。用来核对定义，不复制代码。MACD 分开保存 DIF、DEA 和柱值。若按两倍差展示，图例和筛选阈值需明确倍数。KDJ 不直接用另一套随机指标替代。 |
| [RQAlpha 模块说明](https://github.com/ricequant/rqalpha/blob/master/README.rst) · [附加许可条款](https://github.com/ricequant/rqalpha/blob/master/LICENSE) | 证券回测、模拟撮合、数据分析模块 | 已有可核对的资金账本，切换成本高。上游含个人商业用途及组织使用限制，当前不接入、不打包。 |
| [Qlib 滚动任务](https://github.com/microsoft/qlib/blob/main/qlib/workflow/task/gen.py#L142) · [LightGBM 配置](https://github.com/microsoft/qlib/blob/main/examples/benchmarks/LightGBM/workflow_config_lightgbm_Alpha158.yaml) · [MIT](https://github.com/microsoft/qlib/blob/main/LICENSE) | 滚动时间窗、数据集与模型配置、基准对照 | 模型阶段再评估独立研究环境。沿用本地 LightGBM 和 SHAP 验证。固定间隔不能替代逐条检查标签的实际退出时间，尤其遇到停牌或连续跌停。 |

## 两次本地兼容性检查

[验证条件与命令](../research/integration_lab/README.md) · [可复跑脚本](../research/integration_lab/check_components.py)。Windows、Python 3.12、DuckDB 1.4.3、NumPy 2.5.5、pandas 3.1.2。仅测试组件正确性，未进行新策略收益实验。

1. TA-Lib 0.8.4 读取 000001 和 600127 截至 2026-09-24 的各 300 根有效未复权日线。MA5/10/20 与直接求均值相符。固定起点从 250 根追加到 300 根，原有均线、MACD、RSI、布林带结果不变。相同终点只取 110 根计算，末日 DIF 与 300 根结果的绝对差分别为 0.000155808、0.000094481。应固定递推起点或承接已验证的指标状态，计算后再裁剪显示。不能根据用户选择的窗口临时改变起点。
2. QuantStats 0.0.86 读取冻结 X 组合的 663 个日收益，累计收益 23.953%、最大回撤 −45.058%、夏普 0.400，均与标准费用汇总表一致。临时 HTML 生成成功，但绘图库给出刻度标签警告，导出前需再核对年份和中文显示。没有验证所有报告指标，不得把这个结果套用到公开 R。

## 集成前的检查

- 新依赖先在隔离环境验证安装、断网运行、版本锁定与移除，再决定是否随应用分发。失败时核心选股与原始行情查询仍可用。
- 日期、复权基准、停牌、预热、空值、金额和成交量单位都要进入数据说明。给定相同版本的输入和配置，图表、筛选和回测使用相同数值。只在界面四舍五入。
- 只向网页暴露结构化策略条件。禁止直接执行网页输入、模型输出或来源未核验的 Python、SQL 和脚本。报告默认使用本地数据，不上传自选股、笔记或资金记录。
