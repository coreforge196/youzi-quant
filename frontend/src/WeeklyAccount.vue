<script setup lang="ts">
/** 按账户的连续净值比较周目标、资金变化和成本影响。 */
import { computed, ref } from 'vue'
import { percent } from '@/market'
import DailyGoals, {type DailyTarget, type MarketWeeks} from '@/DailyGoals.vue'
import DataList from '@/DataList.vue'
import SelectField from '@/SelectField.vue'
import EquityChart from '@/EquityChart.vue'

interface Period {
  start:string
  end:string
  opening:number
  balance:number
  total:number
  profit:number
}
interface Week extends Period {
  target:number
  days:number
  reached:boolean
}
interface Summary extends Period {
  drawdown:number
  closed:number
  win:number|null
}
interface ExitRow {
  signal:string
  code:string
  entry:string
  exit:string
  trigger?:string|null
  reason?:string
  at_open:boolean
  risk?:number
  profit:number
  net:number
}
interface Account extends Summary {
  daily_target?:DailyTarget
  breakdown?:{wins:number,losses:number,average_win:number|null,average_loss:number|null,per_trade:number|null}
  exits?:Record<string,number>
  exit_rows?:ExitRow[]
  strategy:string
  stress:boolean
  annual:number|null
  realized:number
  floating:number
  remaining:number
  fees:number
  curve:number[]
  history:Summary
  recent:Summary|null
  forward?:Summary|null
  yearly:Summary[]
  monthly?:{target:number, count:number, hits:number, passed:boolean, months:Week[], pending:Week|null}
  weekly:{
    positive:number
    count:number
    passed:boolean
    hits:number
    target:number
    best:Week|null
    worst:Week|null
    median:number|null
    pending:Week|null
    weeks:Week[]
    rolling_best:Week|null
    rolling_count:number
    rolling_hits:number
  }
}
export interface AccountReport {
  days:string[]
  capital:number
  market?:MarketWeeks
  threshold?:number
  results:Account[]
}
const props=defineProps<{report:AccountReport, rotation?:boolean, preferred?:string}>()
const selected=ref(props.preferred??props.report.results[0].strategy)
const stress=ref(false)
const groups=computed(()=>props.report.results.filter(r=>r.stress===stress.value))
const account=computed(()=>groups.value.find(r=>r.strategy===selected.value)??groups.value[0])
const week=computed(()=>account.value.weekly)
const month=computed(()=>account.value.monthly)
const monthRows=computed(()=>[...(month.value?.months??[])].reverse())
const rows=computed(()=>[...week.value.weeks].reverse())
const tabs=props.rotation ? ['方案对比','周度明细','账户曲线','退出明细'] : ['周度明细','方案对比','账户曲线']
const daily=computed(()=>account.value.daily_target)
if (month.value) tabs.splice(tabs.indexOf('周度明细')+1,0,'月度明细')
if (props.report.market && daily.value) tabs.push('强行情日收益')
const tab=ref(tabs[0])
const money=(n:number)=>n.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})
const rate=(n:number|null)=>n===null?'—':n.toFixed(2)+'%'
</script>

<template>
  <section class="report">
    <div class="tools actions">
      <SelectField>
        <select v-model="selected" aria-label="账户回测方案">
          <option v-for="r in groups" :key="r.strategy" :value="r.strategy">{{ r.strategy }}</option>
        </select>
      </SelectField>
      <button :aria-pressed="!stress" @click="stress=false">标准费用</button>
      <button :aria-pressed="stress" @click="stress=true">压力费用</button>
      <span class="interval">{{ account.start }} 至 {{ account.end }} · 本金 {{ money(report.capital) }} 元</span>
    </div>
    <div class="headline">
      <div>
        <h3>账户周收益 ≥ {{ week.target }}%</h3>
        <strong>{{ week.hits }} / {{ week.count }} 周</strong>
        <span>{{ week.count ? (week.passed?'每周达标':'未达到每周目标') : '暂无完整周' }}</span>
      </div>
      <div v-if="month">
        <h3>账户月收益 ≥ {{ month.target }}%</h3>
        <strong>{{ month.hits }} / {{ month.count }} 月</strong>
        <span>{{ month.count ? (month.passed?'每月达标':'未达到每月目标') : '暂无完整月' }}</span>
      </div>
      <div v-else><span>最好一周</span><b>{{ percent(week.best?.total??null) }}</b><span>{{ week.best?.end }}</span></div>
      <div><span>最差一周</span><b>{{ percent(week.worst?.total??null) }}</b><span>{{ week.worst?.end }}</span></div>
      <div><span>周收益中位数</span><b>{{ percent(week.median) }}</b><span>盈利 {{ week.positive }} 周</span></div>
      <div><span>期末净值（元）</span><b>{{ money(account.balance) }}</b><span>全程 {{ percent(account.total) }}</span></div>
      <div><span>最大回撤</span><b>{{ percent(account.drawdown) }}</b><span>年化 {{ percent(account.annual) }}</span></div>
    </div>
    <p v-if="account.breakdown" class="pending">已平仓 {{ account.closed }} 笔，盈利 {{ account.breakdown.wins }} 笔，亏损 {{ account.breakdown.losses }} 笔。<template v-if="account.breakdown.average_win!=null">平均每笔盈利 {{ money(account.breakdown.average_win) }} 元。</template><template v-if="account.breakdown.average_loss!=null">平均每笔亏损 {{ money(-account.breakdown.average_loss) }} 元。</template><template v-if="account.breakdown.per_trade!=null">合计平均每笔净盈亏 {{ money(account.breakdown.per_trade) }} 元。</template></p>
    <p v-if="rotation" class="pending">胜率 {{ rate(account.win) }} · 年化 {{ percent(account.annual) }} · 年化仅作统计。以上为历史回测，对照账户单独记账。</p>
    <p v-if="month?.pending" class="pending">本月核验至 {{ month.pending.end }}，月收益 {{ percent(month.pending.total) }}，目标净值 {{ money(month.pending.target) }} 元。暂不计入达标月数。</p>
    <p v-if="week.pending" class="pending">本周核验至 {{ week.pending.end }}，暂不计入达标周数。周初 {{ money(week.pending.opening) }} 元，周收益 {{ percent(week.pending.total) }}，目标净值 {{ money(week.pending.target) }} 元。</p>
    <p v-if="rotation && 'forward' in account" class="pending">
      <template v-if="account.forward">向前观察 · {{ account.forward.start }} 至 {{ account.forward.end }}　净收益 {{ percent(account.forward.total) }}（{{ money(account.forward.profit) }} 元） · 平仓 {{ account.forward.closed }} 笔 · 最大回撤 {{ percent(account.forward.drawdown) }}</template>
      <template v-else>向前观察等待 2026-12-17 之后的核验日线，之前的数据已用于历史研究。</template>
    </p>
    <div class="tabs actions">
      <button v-for="name in tabs" :key="name" :aria-pressed="tab===name" @click="tab=name">{{ name }}</button>
    </div>
    <DailyGoals v-if="tab==='强行情日收益' && daily && report.market" :data="daily" :market="report.market" :reset="selected+stress"/>
    <template v-else-if="tab==='周度明细'">
      <p>最好一周 {{ percent(week.best?.total??null) }} · 截至 {{ week.best?.end??'—' }}</p>
      <p>每周从上周末净值起算，含空仓周和节假日短周。另按滚动五交易日，{{ week.rolling_count }} 个重叠窗口中 {{ week.rolling_hits }} 个达标，最高 {{ percent(week.rolling_best?.total??null) }}。</p>
      <DataList label="账户周度明细" :items="rows" :identify="r=>r.end" :reset="selected+stress"
        :fields="{首日:r=>r.start,末日:r=>r.end,交易日:r=>r.days,周初净值:r=>r.opening,周末净值:r=>r.balance,净盈亏:r=>r.profit,周收益:r=>r.total,目标净值:r=>r.target,结果:r=>r.reached?'达标':'未达标'}">
        <template #周初净值="{row}">{{ money(row.opening) }}</template>
        <template #周末净值="{row}">{{ money(row.balance) }}</template>
        <template #净盈亏="{row}">{{ money(row.profit) }}</template>
        <template #目标净值="{row}">{{ money(row.target) }}</template>
        <template #周收益="{row}"><b>{{ percent(row.total) }}</b></template>
      </DataList>
    </template>
    <template v-else-if="tab==='月度明细' && month">
      <p>沿用上月期末权益，空仓月也计入。月末如遇休市，可能需要次月行情确认。</p>
      <DataList label="账户月度明细" :items="monthRows" :identify="r=>r.end" :reset="selected+stress"
        :fields="{首日:r=>r.start,末日:r=>r.end,交易日:r=>r.days,月初净值:r=>r.opening,月末净值:r=>r.balance,净盈亏:r=>r.profit,月收益:r=>r.total,目标净值:r=>r.target,结果:r=>r.reached?'达标':'未达标'}">
        <template #月初净值="{row}">{{ money(row.opening) }}</template>
        <template #月末净值="{row}">{{ money(row.balance) }}</template>
        <template #净盈亏="{row}">{{ money(row.profit) }}</template>
        <template #目标净值="{row}">{{ money(row.target) }}</template>
        <template #月收益="{row}"><b>{{ percent(row.total) }}</b></template>
      </DataList>
    </template>
    <template v-else-if="tab==='方案对比'">
      <p>同一账户全程滚动，不在增量起点重置本金。前段截至 {{ account.history.end }}，后段仅统计之后已核验的交易日。</p>
      <DataList label="账户方案对比" :items="groups" :identify="g=>g.strategy" :reset="Number(stress)"
        :fields="{方案:g=>g.strategy,平仓:g=>g.closed,胜率:g=>g.win,达标周:g=>g.weekly.hits,达标月:g=>g.monthly?.hits,最佳周:g=>g.weekly.best?.total,最差周:g=>g.weekly.worst?.total,前段:g=>g.history.total,后段:g=>g.recent?.total,全程收益:g=>g.total,期末净值:g=>g.balance,最大回撤:g=>g.drawdown}">
        <template #胜率="{row}">{{ rate(row.win) }}</template>
        <template #最佳周="{row}">{{ percent(row.weekly.best?.total??null) }}</template>
        <template #最差周="{row}">{{ percent(row.weekly.worst?.total??null) }}</template>
        <template #前段="{row}">{{ percent(row.history.total) }}</template>
        <template #后段="{row}">{{ percent(row.recent?.total??null) }}</template>
        <template #全程收益="{row}">{{ percent(row.total) }}</template>
        <template #期末净值="{row}">{{ money(row.balance) }}</template>
        <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
        <template #actions="{row}"><button @click="selected=row.strategy;tab='账户曲线'">看曲线</button></template>
      </DataList>
    </template>
    <template v-else-if="tab==='退出明细'">
      <p>累计平仓 {{ account.closed }} 笔<span v-for="(count,reason) in account.exits" :key="reason"> · {{ reason }} {{ count }} 笔</span>。最多列出最近 50 笔，按实际退出日倒序。</p>
      <DataList label="账户退出明细" :items="account.exit_rows??[]" :identify="r=>r.code+r.entry" :reset="selected+stress"
        :fields="{股票:r=>r.code,信号日:r=>r.signal,买入日:r=>r.entry,风险幅度:r=>r.risk,触发日:r=>r.trigger,卖出日:r=>r.exit,成交时点:r=>r.at_open?'开盘':'收盘',退出原因:r=>r.reason??'到期',净盈亏:r=>r.profit,单笔收益:r=>r.net}">
        <template #风险幅度="{row}">{{ rate(row.risk??null) }}</template>
        <template #净盈亏="{row}">{{ money(row.profit) }}</template>
        <template #单笔收益="{row}">{{ percent(row.net) }}</template>
      </DataList>
    </template>
    <template v-else>
      <p>已实现 {{ money(account.realized) }} 元 · 持仓浮盈亏 {{ money(account.floating) }} 元 · 实付费用 {{ money(account.fees) }} 元 · 期末持仓 {{ account.remaining }} 只。浮盈亏预扣预计卖费。</p>
      <EquityChart :days="report.days" :curve="account.curve" :capital="report.capital"/>
      <DataList label="账户分年表现" :items="account.yearly" :identify="r=>r.start"
        :fields="{起始日:r=>r.start,截至:r=>r.end,平仓:r=>r.closed,胜率:r=>r.win,净盈亏:r=>r.profit,区间收益:r=>r.total,最大回撤:r=>r.drawdown}">
        <template #胜率="{row}">{{ rate(row.win) }}</template>
        <template #净盈亏="{row}">{{ money(row.profit) }}</template>
        <template #区间收益="{row}">{{ percent(row.total) }}</template>
        <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
      </DataList>
    </template>
    <details>
      <summary>查看回测假设与限制</summary>
      <p v-if="rotation">2～10 元主板缩量整理候选。次日开盘低于信号收盘价的 103% 才尝试买入，每只预算上限为净值六分之一，最多三只。标明 1 日或 3 日的方案在买入后对应交易日收盘尝试退出，其他方案默认第 5 日。动态组另设 3%～6% 止损，收盘浮盈达到 6% 后按同等回撤幅度跟踪止盈。收盘触发后最早下个交易日开盘尝试卖出。</p>
      <p v-else>2～10 元强势回调候选。主方案按季度训练，取预计扣费收益超过 {{ report.threshold }}% 的前三只，次日开盘低于信号收盘价才尝试买入。单股预算为净值六分之一，最多持有三只，买入后下一交易日收盘尝试退出。弱势早退组在买入日收跌至开盘价的 96% 或以下，次日尝试开盘卖出。</p>
      <p><template v-if="!rotation">增强前三复用其他实验评分，单股预算三分之一。</template>买卖费率为 {{ stress?'0.18% 和 0.23%':'0.08% 和 0.13%' }}，日线估算成交，停牌或跌停可能推迟退出。历史窗口已查看，对照账户不影响个人模拟盘。</p>
    </details>
  </section>
</template>

<style scoped>
.report { font-variant-numeric:tabular-nums; border-top:1px solid var(--border) }
.tools,.tabs { padding:14px 18px; flex-wrap:wrap }
.interval { margin-left:auto }
.interval,p,.headline span { font-size:13px; color:var(--muted) }
.tabs button,.tools button { padding:7px 12px }
button[aria-pressed=true] { background:var(--soft); color:var(--accent); border-color:var(--accent) }
.headline { display:grid; grid-template-columns:1.45fr repeat(5,1fr); gap:16px; padding:18px; background:var(--tint) }
.headline div { display:grid; gap:6px; align-content:space-between }
h3 { margin:0; font-size:14px }
.headline strong { color:var(--accent); font-size:22px }
.headline b { font-size:18px }
p { margin:0 18px 14px; line-height:1.75 }
.pending { margin:12px 18px 0 }
summary { padding:14px 18px; cursor:pointer; color:var(--accent) }
@media(max-width:1120px) { .headline { grid-template-columns:repeat(3,1fr) } }
@media(max-width:680px) { .headline { grid-template-columns:repeat(2,1fr) } .interval { margin-left:0 } }
</style>
