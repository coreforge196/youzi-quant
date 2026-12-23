<script lang="ts">
/** 单仓连续权益。金额为元，区间首日、末日、交易日数、期末净值均来自同一账本。 */
type Mark = [string, string, number, number]
interface GoalAccount {
  summary: {
    total:number
    win:number
    closed:number
    remaining:number
    drawdown:number
    months:number
    hits:number
    trimmed:number
  }
  days:number
  annual:number
  week_hits:number
  forced_flat_weeks?:number | null
  week_count:number
  full:number
  daily2:number
  daily5:number
  weeks:Mark[]
  months:Mark[]
  years:Mark[]
}
const methods = { base:'量价择强', learned:'强中择优', joint:'盈亏兼顾' }
type Method = keyof typeof methods
export type GoalReport = Record<'2019'|'2024', Record<Method, GoalAccount>>
</script>

<script setup lang="ts">
import { computed, ref } from 'vue'
import DataList from '@/DataList.vue'
import { percent, tone } from '@/market'

const props = defineProps<{
  /** 两个起点独立从四万元开始，年份之间连续结转。 */
  records:GoalReport
  end:string
  initial:Method
}>()
const units = { years:'年度', months:'月度', weeks:'每周' }
const targets = { weeks:40, months:30 }
const start = ref<keyof GoalReport>('2019')
const method = ref<Method>(props.initial)
const unit = ref<keyof typeof units>('years')
const account = computed(()=>props.records[start.value][method.value])
const summary = computed(()=>account.value.summary)
const money = new Intl.NumberFormat('zh-CN',{ minimumFractionDigits:2, maximumFractionDigits:2 })
const balance = computed(()=>account.value.years.at(-1)![3])
const gap = (value:number) => value>=80 ? '达到 80%' : value>=60 ? '达到 60%' : '距 60% 差 '+(60-value).toFixed(2)+' 个百分点'
function intervals(key:keyof typeof units) {
  const marks = account.value[key]
  return marks.map(([first,last,days,nav],i)=>{
    const opening = i ? marks[i-1][3] : 40000
    const profit = Math.round(nav*100) - Math.round(opening*100)
    const rate = 100*profit/Math.round(opening*100)
    // 冻结截止日为周四，也处于月中和年中。
    const pending = last===props.end
    const range = first+' 至 '+(first.slice(0,4)===last.slice(0,4) ? last.slice(5) : last)
    const label = key==='years' ? first.slice(0,4)+' 年' : key==='months' ? first.slice(0,7) : range
    return { first, label, days, opening, nav, profit:profit/100, rate,
      status:pending ? '未结束' : key==='years' ? '已结束' : rate>=targets[key] ? '达标' : '未达标' }
  })
}
const rows = computed(()=>intervals(unit.value).reverse())
const weekly = computed(()=>{
  const weeks = intervals('weeks').slice(0,account.value.week_count)
  const rates = weeks.map(w=>w.rate).sort((a,b)=>a-b)
  const n = rates.length
  return { latest:weeks[n-1], mean:rates.reduce((a,b)=>a+b,0)/n, median:(rates[Math.floor((n-1)/2)]+rates[Math.floor(n/2)])/2,
    best:rates[n-1], worst:rates[0], positive:rates.filter(r=>r>0).length, flat:rates.filter(r=>r===0).length }
})
</script>

<template>
  <div role="group" class="goals" aria-label="连续账户收益目标">
    <div class="switches">
      <div class="periods" role="group" aria-label="收益方法">
        <button v-for="(name,key) in methods" :key="key" :aria-pressed="method===key" @click="method=key">{{ name }}</button>
      </div>
      <div class="periods" role="group" aria-label="账户起点">
        <button :aria-pressed="start==='2019'" @click="start='2019'">2019 起 · 全程</button>
        <button :aria-pressed="start==='2024'" @click="start='2024'">2024 起</button>
      </div>
    </div>
    <p>单独方法回测 · {{ start }} 年初投入 4 万元，连续 {{ account.days }} 个交易日至 {{ end }}，年初不重置资金。</p>
    <div class="balance">
      <div>累计净收益 <b :class="tone(summary.total)">{{ percent(summary.total) }}</b></div>
      <span>净盈亏 <b>{{ money.format(balance-40000) }}</b> 元</span>
      <span>期末权益 <b>{{ money.format(balance) }}</b> 元</span>
      <span>最大回撤 <b>{{ percent(summary.drawdown) }}</b></span>
    </div>
    <dl>
      <div><dt>周收益 ≥ 40%</dt><dd>{{ account.week_hits }} / {{ account.week_count }} 周</dd>完整周均值 {{ percent(weekly.mean) }}</div>
      <div><dt>月收益 ≥ 30%</dt><dd>{{ summary.hits }} / {{ summary.months }} 月</dd>仅统计完整月份</div>
      <div><dt>复合年化</dt><dd>{{ percent(account.annual) }}</dd>仅供参考，不参与达标判定</div>
      <div><dt>平仓胜率 · {{ summary.closed }} 笔</dt><dd>{{ summary.win.toFixed(2) }}%</dd>{{ gap(summary.win) }}</div>
    </dl>
    <p v-if="account.forced_flat_weeks" class="limit">在 {{ account.week_count }} 个完整周中，按当前股票池和持仓期限，至少有 <b>{{ account.forced_flat_weeks }} 周</b>只能空仓。仅调整排名无法每周达标。</p>
    <p>最近完整周（{{ weekly.latest.label }}）净收益 <b :class="tone(weekly.latest.rate)">{{ percent(weekly.latest.rate) }}</b>。完整周中，盈利 {{ weekly.positive }} 周，持平 {{ weekly.flat }} 周，亏损 {{ account.week_count-weekly.positive-weekly.flat }} 周。周中位数 {{ percent(weekly.median) }}，最佳 {{ percent(weekly.best) }}，最差 {{ percent(weekly.worst) }}。</p>
    <p>在 {{ account.full }} 个满五天的交易周中，连续五天每天收益 ≥ 2% 的有 {{ account.daily2 }} 周，每天 ≥ 5% 的有 {{ account.daily5 }} 周。</p>
    <div class="switches">
      <div class="periods" role="group" aria-label="收益明细">
        <button v-for="(name,key) in units" :key="key" :aria-pressed="unit===key" @click="unit=key">{{ name }}</button>
      </div>
      <span v-if="unit==='years'">年度收益仅作统计</span>
      <span v-else>{{ units[unit] }}净收益目标 ≥ {{ targets[unit] }}% · 未结束期间不判定达标</span>
    </div>
    <DataList label="分期收益" :items="rows" :identify="r=>r.first" :reset="start+method+unit" mobile-sort
      :fields="{期间:r=>r.first,交易日:r=>r.days,期初权益:r=>r.opening,期末权益:r=>r.nav,净盈亏:r=>r.profit,净收益:r=>r.rate,结果:r=>r.status}">
      <template #期间="{row}">{{ row.label }}</template>
      <template #期初权益="{row}">{{ money.format(row.opening) }}</template>
      <template #期末权益="{row}">{{ money.format(row.nav) }}</template>
      <template #净盈亏="{row}">{{ money.format(row.profit) }}</template>
      <template #净收益="{row}"><b :class="tone(row.rate)">{{ percent(row.rate) }}</b></template>
    </DataList>
    <p>单仓日线模拟，含空仓周与假期短周。买卖费率分别为 0.08% 和 0.13%，期末 {{ summary.remaining }} 笔未平仓按扣费估值。去掉盈利最高的三笔信号重跑，累计 {{ percent(summary.trimmed) }}。年化按 242 个交易日折算。历史区间已反复研究，盘中成交可能不同。</p>
  </div>
</template>

<style scoped>
.goals { font-variant-numeric:tabular-nums; font-size:13px }
.switches,.balance { display:flex; gap:8px 12px; flex-wrap:wrap; align-items:center; justify-content:space-between }
.switches { margin:12px 0 8px }
p,.switches span,dl { color:var(--muted); line-height:1.7 }
p { margin:6px 0 }
.limit { color:var(--amber) }
.balance { margin:14px 0 10px }
.balance div b { font-size:22px; margin-left:4px }
dl { margin:0 0 10px; display:grid; grid-template-columns:repeat(4,1fr); background:var(--tint); border-radius:8px; padding:14px; gap:12px; font-size:12px }
dd { font-weight:600; font-size:18px; margin:0; color:var(--ink) }
dt { font-size:13px }
.goals :deep(td),.goals :deep(th) { padding:9px 7px }
@media(max-width:720px) {
  dl,.balance { display:grid; grid-template-columns:repeat(2,1fr); font-size:12px }
  .balance div { grid-column:1/-1 }
  .balance span:last-child { grid-column:1/-1 }
  .periods button { font-size:12px; padding:6px 8px }
  .goals :deep(td) { padding:0 }
}
</style>
