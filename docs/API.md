# 本机接口

## 缩量回踩观察

- `GET /api/v1/flow/candidates` 的 `waves.coils` 独立于 `items` 和正式排名。未核验或不可用为 null，可用但无匹配为空数组。每项有 code、name、price（元）、change（小数涨跌幅）、amount（亿元）、ratio（当日量 / 此前五日均量）、draw（距前五日最高收盘的回落比例）、active（前十日强势天数）。
- `GET /api/v1/outlook/{code}/{day}` 的 `coils` 为截至所选日近 20 个交易日按时间正序的观察，字段为 day、high（此前五日最高收盘，元）、ratio、draw、active。历史缺失时不填造信号。与 timing、breakout 和 portfolio 的成交事件分开。

`GET /api/v1/outlook/{code}/{day}` 额外返回 `breakout`，沿用 `timing` 结构。放量突破独立复盘的事件均为观察，`signal` 为收盘确认，`buy` 和 `sell` 是逐日模拟，`gap` 表示核验失败或中断。事件内的 `proof` 以相应确认日为界，`passed` 始终为假。不会写入账户。

服务地址为 http://127.0.0.1:8765，交互文档在 /docs。以下路径统一加 /api/v1。写请求必须带 X-Lab 请求头，值为 local。只在本机同源页面使用，不对外提供账户鉴权。

| 请求 | 用途 |
| --- | --- |
| GET /live-candle/{code}/{day} | day 传上一核验日。snapshot 返回 code、prior、previous、time（北京时间）、change（%）、source 和 bar，依次为日期、现、开、高、低、手、万元。verified 表示已有今日正式数据。closed、history、gap、unavailable 时不叠加。仅供展示 |
| GET /model-paper | 独立模型账户。enabled 为新信号开关，started 为首次启用时间，day 为最后入账核验日。accounts 按策略返回净值、盈亏、胜率、回撤、持仓、已冻结待买委托和已平仓明细。金额单位为元，比例单位为百分数 |
| PUT /model-paper/schedule | 布尔 enabled 控制接受当晚新信号。后续训练继续结算旧持仓。GET /status 的 model_paper 返回设置，GET /jobs?kind=model_paper 查询开关及结算日志 |
| GET /outlook/{code}/{day} | 截至指定日的同股历史窗口、均线、涨幅、退出观察和 1、3、5 日统计。name 为当日已核验增量简称，旧快照可为空。previous 为参考昨收，adjusted 为本次短线指标衔接的已核验除权日期。indicators 为截至当日日线的 KDJ、MACD 和变化，不足 60 根连续日线时为 null。entry 返回短线观察价 trigger、失效边界 invalid、所需涨幅 gap、暂停原因 pause 和第 1、2、3 日累计确认比例 rates。样本不足 20 次时 horizons 和 rates 为空 |
| GET /history/status | 只读历史库文件与有效分片，返回 state、size、expected（字节）。verified 为校验通过，invalid 为本地文件异常，missing、partial、corrupt 分别为未安装、下载中断和分片损坏 |
| GET /paper/{account}/intraday/{code} | side 可选 buy（默认）或 sell。day 为昨收核对日期，observed 为当日报价时间，close 为当前报价（分）。卖出不受买入价格范围限制 |
| POST /paper/{account}/intraday/sell | 提交 version、code、shares、limit（分）。可卖股份扣除当日买入及冻结份额。服务端核验新增成交和卖出限价后同步记账 |
| POST /paper/{account}/sync | 提交 version。只在无旧挂单时同步至最新连续核验日。有旧委托、权益异常或缺口则拒绝整次写入 |
| POST /paper/{account}/intraday | 仅模拟买入，提交 version、code、shares、limit（分），按服务端新报价和新增成交量判断。未成交不挂单。持仓 locked_today 待日线核验 |
| GET /entry | 可选 strategy 为 momentum（默认）、rebound 或 breakout，其他值返回 422。只读当天同一范围最近两轮扫描，返回 observed、previous_scan、rows。无扫描时 observed 为空。个股的 state、reason 表示判定与原因，floor 和 cap 单位为元，valid_for 为本轮状态剩余秒数。不会触发采集或委托 |
| GET /study | 读取当前价格范围的策略复盘。可选 day 和 scan_id。指定轮次按当时状态回看，省略 scan_id 时含日线后续结算。无相应版本时 report 为空 |
| GET /flow | 量价择强的核验日、正式首名或未入选原因、模型季度与关联模拟账户。model 保留 flow |
| GET /flow/candidates | 当日只读初筛。items 中的 patterns.matched 为 nr7、contraction、pullback 的任意组合，分别对应七日窄幅、缩量蓄势、十日线回踩。价格用元，ranges 用小数。attribution 为排序模型基准分 base 及 factors，每项含中文 name、展示值 value、单位 unit、加减分 contribution。百分数与百分点值已乘 100。未评分或归因不可用时 attribution 为 null |
| GET /flow/pattern-review | 只读实验 44 对照摘要。segments 按 2017、2024 起算分组，收益、胜率、回撤单位均为百分数。报告缺失或校验失败时返回 null，不启动训练。latest_year 为截至报告日的量价择强年初独立重启摘要，金额为元，百分数已乘 100。该项校验失败时单独返回 null。diagnostics 按起算年 2017、2024、2026 提供量价择强的完整月计数、月净收益百分数、随机组对照、事后启动机会和一字涨停退出净贡献（元）。摘要损坏时该项返回 null，前瞻不使用此数据 |
| GET /flow/forward | 普涨低吸与量价择强的只读前瞻对照。after 为排除的最后日期，through 为当前核验日，days 为有下一交易日的信号日数，covered、missing、late、invalid 分别为覆盖、缺失、迟到及无效日期数。waiting 等待新数据，blocked 表示日历或数据异常，ready 提供两个独立研究账户 flow 和 discount。未成交净收益、回撤为 null，未平仓胜率为 null |
| GET /flow/history | 只读已冻结并通过季度指纹核对的信号摘要，未选股时股票字段为 null |
| GET /active-flow | 只读最近连续核验日的量价强股，covered 为公开买入榜覆盖日数，buy_days 为不同上榜日期数，缺覆盖为 null。GET /entry 的 strength 为同口径盘中核对结果 |
| GET /study/timing | 启动前观察。current 只含截止日信号与模型加分项，recent 为历史信号核验，examples 为五股独立回看，results 为两时段、四组、两持有期及两档费用的账户与事件结果。无完整结果返回 null |
| GET /study/anticipate、GET /study/first-board | 首板前一日、首板后延续的独立研究对照。均不写入模拟盘 |
| GET /study/model | 只读最近成功的滚动验证、增量检验与最新研究评分。无模型时 report 为空。可选 report.full 下的 periods 为 1、3 日实验，exploration 为第 5 日四成探索，events 为全候选独立单笔分布。history 与 recent 分区。可选 report.full.account 提供交易日、季度训练边界、标准及压力费用下的连续账户净值、分年统计、weekly 完整交易周、pending 未结束周和滚动五日对照。report.full.rotation 含多期限账户对照、最近 50 笔退出、向前观察 forward、题材 topics、候选 candidates、季度 folds 和逐日 daily 训练边界。rotation.technical 提供长历史特征、分季训练数及覆盖，candidates 中 indicators 为指标原值，technical 为双指标组净收益估计，direction 为未校准的分类分数。收益率单位为百分数，缺失年化为 null |
| PUT /study/model/schedule | 布尔 enabled。新核验日盘外自动重训。GET /status 返回 training.enabled、processed、retry_after |
| POST /jobs/train | 手动运行一次训练，返回任务 id。GET /jobs?kind=train 可查人工或自动训练日志。输入是本机冻结样本和已核验增量，不请求 OpenAI |
| GET /study/performance | 当前价格范围所有采样日的三组独立模拟统计。每个交易日仅取最后一轮，未退出不计胜率 |
| POST /study/{scan_id}/briefing | 用户触发模型选择核验重点。只传当时的市场汇总和公开标题，校验索引和选项，缓存首个有效结果 |
| GET /stages | 默认当天，可选 day。返回当前价格范围下各时段的实际采集时间、覆盖率、watch 及 pullbacks，未成功阶段不返回 |
| PUT /stages/{kind} | 分时选股各自开关，kind 仅 auction、tail、preview、recheck，提交 enabled 布尔值。依赖自动选股总开关，只在有效窗口尝试 |
| GET /discovery | 按当前价格范围读取最近观察结果和轮次，可选 day、scan_id。时间为北京时间。新轮次提供 rating_version、rated、comparison 及个股 rating、anchor，历史轮次可能无评分字段 |
| PUT /discovery/schedule | 仅接受布尔字段 enabled，默认关闭 |
| GET /discovery/{day}/{code}/minutes | 可选 scan_id。限对应快照已观察股票，只存首次成功版本，captured 为实际获取时间，缺观察记录返回 404，分时超出来源覆盖或核验不通过返回 409 |
| GET /events、POST /events | 近七日收录。raw_count 为原始链接数，rows 为合并后的事件，others 保留同组其他原文。另有 calendar、sources、failures 与 checked。POST 由本机手动触发，失败保留缓存 |
| PUT /events/schedule | 请求体仅含布尔 enabled。独立启停约五分钟一次的公开消息采集，新库默认关闭。GET /status 的 news_enabled 反映开关。GET /jobs?kind=news 分页查看 |
| GET /events/context?at=2026-12-17T14:50:00 | 截至选股时刻可见的题材证据、行业映射 mapping、分类日期 vintage、收盘对照日 close_day 和分行业样本。无时区按北京时间，未来时间拒绝。新分时与盘中快照的 industry 提供同轮分行业统计 |
| GET /sectors/{batch} | 返回指定正式归档的前五日涨停池分行业去重股数、上榜次数和活跃日数 |
| GET /briefing、POST /briefing | GET 查询 configured、model 与 reasoning_effort，强度为空时使用模型默认值。POST 主动请求一次 AI 研判并返回本次配置与结果。强度配置无效或未配置密钥时生成请求返回 409，服务不可用返回 502，不回显密钥 |
| GET /paper、POST /paper | 列出账户及可用交易日，或以 day 与 capital（整数元）新建独立模拟账户。返回的资金、报价均为分 |
| GET /paper/{id}、GET /paper/{id}/quote/{code} | 账户返回下一可推进日期 following 或紧邻未核验日 unverified_day。二者均为空时尚无后续日线。待处理委托说明按当前数据生成，读取不会改变账户版本。报价接口只取账户当日价格 |
| PUT /paper/{id}/auto-intraday | 提交 version 与 enabled，single_full 为可选布尔值，省略沿用账户设置。true 表示仅核验一只活跃强股首选，空仓且无挂单时按可用余额含费买入最大整手，未成交不递补。开启时仅允许手动卖出，false 表示每次一手。可选 trigger 为 prelaunch（默认）、breakout 或 momentum。按账户开启或切换条件，后续两轮新扫描才可触发。需已开启盘中发现且账户已结算到最新核验日。与收盘自动买入互斥，旧收盘自动单需先处理，版本过期返回 409 |
| PUT /paper/{id}/auto-buy | 提交 version 与 enabled，按模拟账户启停自动买入。仅最新核验日账户可开启 |
| DELETE /paper/{id} | 提交 version 清除该模拟账户快照，保留任务日志与空编号。并发版本过期返回 409 |
| POST /paper/{id}/orders | 提交 version、code、side（buy 或 sell）、shares（整百股）、limit（整数分），锁定资金或持仓 |
| POST /paper/{id}/orders/{number}/cancel、POST /paper/{id}/advance | 提交 version 撤单或向前推进一个交易日。重复版本、无下一日或存在权益异常返回 409 |
| GET /jobs | 可按 kind（auto_buy 或 auto_intraday）和 account 查询单个账户的日志。origin、account、finished 分别为触发来源、模拟账户和结束时间，旧记录可为空。 默认按任务 ID 倒序返回本机日志，可用 sort（started、kind、state、id）和 direction（asc、desc）全量排序，先筛选后分页。page 从 1 开始，size 默认 10，范围 1 至 100。可选 kind 为任务类型（含 daily、auction、tail、preview、recheck），state 为 running、success 或 failed。返回 total 和 rows。 |
| GET /status | 分时开关 stages、最近批次、最近 30 个任务、是否有更早日志 has_more_jobs、日线采集截止日期 market_cutoff 与北京时间截止小时 market_cutoff_hour、当前计划和各进程共享的上次自动检查时间 last_check（北京时间，尚未检查时为空） |
| GET /records | 每日最新正式记录，空库可展示独立样例 |
| GET /records/{batch}/intraday | 最新归档的腾讯当日对照。返回 day、threshold、rows 和 state，ready 表示有报价，gap、closed、unavailable 代表日期可能不连续、无对照时段或无有效行情 |
| GET /records/{batch}/explanation | 指定已发布批次的五日涨停池数量、入池日期、名次和第一项未通过原因。restored 为真时表示已按原输入复算并核对归档。无记录返回 404，不一致返回 409 |
| GET /trends/{batch} | 按已发布批次一次返回候选代码到有成交日收盘价数组的映射，最多 20 个，单位元，日期升序。支持 example，无对应批次返回 404 |
| GET /chart/{batch}/{code} | 按归档批次读取图表 |
| POST /scan | 只读试算，需 X-Lab 为 local。请求示例 `{"day":"2026-09-24","filters":{"volume":"below","multiple":1}}`。也可用已发布的 batch 替换 day。返回 date、batch、filters 和所有池内 rows，rank 为空表示未入选，base 表示是否入选原版，reason 与 base_reason 分别为本次和默认策略的首个排除原因。无数据源 404，休市、历史不足或对照不符 409，参数错误 422 |
| GET /archive | 冻结研究信号，可按 year、code 筛选 |
| GET /archive/{code}/{day} | 读取截至所选日的历史日线 |
| GET /coverage | 历史日线库覆盖或分片进度。增量存在时返回 frozen、extra_bars、pending 和逐日 sessions。last 为最新可筛选日期，原快照条数和增量条数分开统计 |
| GET /price-plan、PUT /price-plan | 本机个人价格设置。min_fen、max_fen 为整数分，capital 为整数元。未设返回 null，沿用原版规则。设置后 records、trends、explanation、report 和 scan 应用同一区间 |
| GET /settings、PUT /settings | 读取或保存 enabled、run_time、retry_minutes、sync_market（默认关闭，开启则自动归档后补采沪深日线） |
| POST /jobs/{kind} | 仅支持 discovery、collect、select、verify、baseline、history、increment。返回 202 与任务 id，通过 /status 看完成状态 |
| GET /report | 最新正式报告，附加 ?download=true 获取 ZIP |

计划设置采用北京时间，run_time 从 18:00 至 23:45，按 15 分钟递增。retry_minutes 支持 15、30、60、120。示例请求体如下。

```json
{"enabled":true,"run_time":"18:30","retry_minutes":60}
```

无正式报告返回 404。任务冲突或归档复核不一致返回 409。参数校验失败或缺少写请求头返回 422。
