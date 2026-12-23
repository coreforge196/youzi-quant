# 强势股回调研究 · 第二轮

下文冻结研究文件均相对于 research/baseline。完整本地副本可用浏览器打开该目录的 pullback_lab.html。数据止于 2026 年 9 月 24 日，主比较期自 2024 年 1 月 2 日起。2026 年单独起算的题材对照与跨年组合口径不同。所有规则均为公开思路的研究假设，不代表具体交易者的交易记录。没有使用营业部席位。彩田路没有足够可靠的本人署名策略材料，未单独归因。

## 默认离线复算

在项目根目录使用 uv 管理的 Python 3.12，或选择“系统设置 → 复核基线”。复核在独立临时目录中执行。下文直接运行研究脚本的命令只适用于隔离副本。

```shell
uv run --project backend --frozen python -X utf8 research/baseline/verify_baseline.py
```

默认用已保存的模型预测和衍生数据复算组合、500 次随机名额对照、分时事件、敏感性和逐笔校验。check.py 会比较资金账本与独立事件的退出日、收益、样本量、训练时间边界和 SHAP 求和。make_report.py 将结果嵌入页面。报告解释文字、个别汇总数字和校验断言对应本次冻结样本，改参数、期间或数据后应重新核对。默认脚本会覆盖同名结果，建议在副本中实验。

## 从文章到实验

library/knowledge.sqlite 中 sources、rules、mapping 为上一轮的 22 篇文章来源及 12 组规则。research_v2 将本轮五项检验关联到公开文章中的思路。S03、S04、S06、S09 等只提供研究线索，分位点、时间点、仓位和模型均为项目设定。整理稿与署名原帖分别标明。v2_ 开头的表为本轮检验结果，表内数字按文本保存，可用 CAST 转换。下列查询可查看参考关系。

```sql
select r.topic, r.definition, s.subject, s.title, s.kind, s.url
from research_v2 r join sources s
on instr(' '||r.inspiration||' ', ' '||s.id||' ')>0;
```

## 表格和复核顺序

- inputs/calendar.csv 含主板情绪输入，signals.csv.gz 保存包括 X 在内的原研究候选，tape.csv.gz 是后续模拟所用的价格切片。以六位文本读取股票代码。开盘为 o、收盘为 p、昨收参考价为 pc。X 规则和费用详见报告最后一节。每日最多三个候选，过滤后不补位。资金按整手、前一日净值六分之一、信号日收盘与涨幅预留估算，现金不计息。
- inputs/predictions.csv 的 pred 为预测值，end 和 net 仅供标签核验，9999 表示无完整标签。模型使用 2021 年起逐年扩展的训练集，只用已完成的退出。训练特征清单和参数见 factors.py。results/tree_shap.csv 是分年平均绝对贡献，contributions.csv 是个股贡献及基准项。预测值和贡献为收益百分点。
- results/summary.csv 是组合总表，standard、stress 对应标准和压力成本。closed 为平仓笔数，maxdd_pct 为最大回撤，exposure_pct 为平均仓位。annual、ledger、trades、skips 保存分年、逐日、逐笔和跳过原因。2026 年按年独立重置和 2024 年起连续持仓由 period 或 start 区分。ledger 的 ret、dd 为小数，其余带 pct 的列是百分数。开盘涨跌停均不成交。日线成交状态仅用于判断行情有效性。
- X 是强行业回调，EQ 只取热或修复，NV 避开冷及降温，ONE 仅取原第一名，AI 仅取预测最高一只，POS 只取正预测股票，PK 取与 POS 同数量的原排序前列。pairs 是 10 日移动块配对差值，单位为基点。permutations 是按信号年与当日候选数分层随机打乱 PK 名额，固定种子 20261216。
- results/states.csv 为逐日情绪，events、groups 是等权事件统计，与有资金限制的组合不同。COOL 是看过分组后才选择的降温子组。exploratory、cool_sensitivity、cool_ledger、cool_trades、year_check 分别是跨时期检查、降幅阈值、净值、交易和年度集中度。早期 X 期末有一笔未退出，按市值计价。两段独立起算。
- inputs/archive.csv 保存历史复盘网址。theme.csv 的 tags 是候选过去 5 天涨停记录中的标签，lead 是同标签其他股票数量最大的一个，others 和 peers 记录其他股票数量及名称。clean_others 去除部分泛化标签，具体正则见 parse_tags.py。缺失时 matched=0，比较时剔除。TM 只要求匹配，TH 需另有至少两只，TC 再去泛词，TK 与 TC 每日名额相同且取 TM 原排序。复盘存在同名、同义词、标签修订及发布时间误差，当前无时间戳快照可确认原貌。
- inputs/minutes.csv、results/minutes_detail.csv 记录开盘及 09:32、09:36 的价格和完整事件收益。分钟字段按原始时间戳使用，未统一各年分钟起止标注。early 以买入后一个交易日 09:36 退出。三时点共同可用是事后配对条件，不能在开盘时预先获知。卖出基准是买入后一个交易日收盘，遇到跌停或停牌顺延。未模拟排队。
- inputs/gaps.csv 用每股过去 20 次有效开盘计算历史分位，results/gap_detail.csv、gap_check.csv 测试正跳空且超过 80 分位。收盘组仅保留可模拟买入的非涨跌停收盘。两种入场样本规模不同。

## 可选的完整重建

以下步骤只在需要重建输入时使用。原始数据库、网页及单股分钟原文件未随附。请先下载 [FREE_DATA_v0](https://github.com/noblechang/a-share-data/releases/tag/FREE_DATA_v0) 的 ashare_pit.duckdb，prepare.py 校验哈希。网页标签可能修订，重新下载未必得到相同结果。需要 curl 和外网，下载会消耗数 GB 空间。使用前确认数据许可和站点访问规则。

```shell
python -m pip install duckdb==2.0.1 numpy==2.3.5 pandas==2.2.3 lightgbm==4.7.0 scipy
python prepare.py ashare_pit.duckdb
python factors.py
python opening_data.py ashare_pit.duckdb
python fetch_min.py
python parse_min.py mins
python fetch_tags.py
python parse_tags.py themes ashare_pit.duckdb
uv run --project backend --frozen python -X utf8 research/baseline/verify_baseline.py
```

[分钟数据](https://huggingface.co/datasets/neigezhu/china-a-share-1min-ohlcv) 来自 neigezhu，采集时数据集版本 ba589a11534825044fe5a6b84838f50ba8d8d188，按 Apache 2.0 提供，附 Apache-2.0.txt。项目抽取部分时间点，做了价格舍入、配对和成交额比较。fetch_min.py 使用 main，复算以包内的冻结切片为准。[每日涨停复盘](https://www.qqswm.com/lianban/) 仅保留提取的标签及来源索引。未收录原文全文。

## 单独验证真实集合竞价成交

本次研究未获取逐笔竞价委托或真实竞价成交表。auction.py 可读取有使用权的 Tushare stk_auction_o 格式 UTF-8 CSV。字段为 ts_code、trade_date、close、amount，示例格式为六位代码加 .SH 或 .SZ、YYYYMMDD、价格、元。需覆盖买入日和此前 20 个交易日。脚本核验竞价收盘价与日线开盘是否相符，并用有效成交额中位数计算倍数，至少需 15 个历史值。结果写入 results/auction_matched.csv，不覆盖原分钟试验。

```shell
python auction.py auction_history.csv
```

也可在已有[历史竞价成交接口权限](https://tushare.pro/document/2?doc_id=353)、本机已安全设置 TUSHARE_TOKEN 环境变量时安装 tushare，运行 python auction.py --fetch。该选项会联网并将结果缓存至本地。接口为盘后归档，仅用于历史验证，无法重建撤单路径。当前只对本地匹配逻辑做了样例测试，未调用付费接口。
