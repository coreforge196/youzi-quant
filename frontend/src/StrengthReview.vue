<script lang="ts">
/** 三种排序均使用同一套日线撮合。百分数已折算，未平仓仓位单列。 */
interface Account {
  total: number
  stress: number
  trimmed: number
  win: number | null
  drawdown: number
  closed: number
  remaining: number
  accelerated: number
  hits: number
  months: number
  /** 净损益以元计。旧汇总没有独立的资金拆分。 */
  realized?: number
  floating?: number
  trimmed_realized?: number
  trimmed_floating?: number
  top3?: number
}
const methods = { base:'原量价', strong:'强势蓄势', learned:'强中择优' }
type Method = keyof typeof methods
const keys = Object.keys(methods) as Method[]
const windows = ['2019','2024','2026'] as const
type Period = typeof windows[number]
export type StrengthReport = Record<Period, Record<Method, Account>>

/** 可选报告缺少一个区间或字段时不展示，旧版回测仍可独立查看。 */
export function completeStrength(data?: StrengthReport | null): data is StrengthReport {
  return windows.every(window => keys.every(method => {
    const row = data?.[window]?.[method]
    return !!row && [row.total, row.stress, row.trimmed, row.drawdown].every(Number.isFinite)
      && [row.closed, row.remaining, row.accelerated, row.hits, row.months].every(n => Number.isInteger(n) && n >= 0)
      && row.accelerated <= row.closed && row.hits <= row.months
      && (row.closed ? Number.isFinite(row.win) : row.win === null)
  }))
}
</script>

<script setup lang="ts">
import { computed, ref } from 'vue'
import DataList from '@/DataList.vue'
import { percent, tone } from '@/market'

const props = defineProps<{
  /** 现有回测接口提供的同口径汇总，切换区间不重新请求。 */
  records: StrengthReport
  end: string
}>()
interface Row extends Account {
  name: string
}
const period = ref<Period>('2024')
const labels = { '2019':'2019–2023', '2024':'2024 起', '2026':'2026 重启' }
const rows = computed<Row[]>(() => keys.map(key => ({
  name:methods[key],
  ...props.records[period.value][key],
})))
const money = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits:2, maximumFractionDigits:2, signDisplay:'exceptZero',
})
const breakdown = computed(() => {
  const { realized, floating, trimmed_realized, trimmed_floating, top3 } = props.records[period.value].learned
  if (realized == null || floating == null || trimmed_realized == null || trimmed_floating == null || top3 == null
    || ![realized, floating, trimmed_realized, trimmed_floating, top3].every(Number.isFinite)) return
  return [
    { name:'标准回测', settled:realized, open:floating },
    { name:'去三笔重跑', settled:trimmed_realized, open:trimmed_floating },
  ]
})
const fields = {
  方法: (r:Row) => r.name,
  累计净收益: (r:Row) => r.total,
  平仓胜率: (r:Row) => r.win,
  最大回撤: (r:Row) => r.drawdown,
  压力净收益: (r:Row) => r.stress,
  去三笔: (r:Row) => r.trimmed,
  平仓笔数: (r:Row) => r.closed,
  加速盈利: (r:Row) => r.accelerated,
  达标月: (r:Row) => r.hits,
}
</script>

<template>
  <div class="strength" role="group" aria-label="强势回测对照">
    <div class="window">
      <div class="periods" role="group" aria-label="强势回测区间">
        <button v-for="key in windows" :key="key" type="button" :aria-pressed="key===period" @click="period=key">
          {{ labels[key] }}
        </button>
      </div>
      <span v-if="period==='2026'">年初空仓至 {{ end }}，与 2024 起的区间重叠</span>
      <span v-else-if="period==='2024'">2024 年初至 {{ end }}</span>
      <span v-else>2019 年初至 2023 年末</span>
    </div>
    <p><strong>此处单独对比强势排序。逆势补位按季度选择强市排序方法。</strong>强势蓄势在正式入选的强势股中沿用原量价排名。强中择优在同一批强势股中重新训练排序。</p>
    <DataList label="强势回测" :items="rows" :fields="fields" :identify="row=>row.name" :reset="period" mobile-sort>
      <template #方法="{row}"><b>{{ row.name }}</b><small v-if="row.remaining">持仓 {{ row.remaining }} 笔</small></template>
      <template #累计净收益="{row}"><b :class="tone(row.total)">{{ percent(row.total) }}</b></template>
      <template #平仓胜率="{row}">{{ row.win == null ? '—' : row.win.toFixed(2)+'%' }}</template>
      <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
      <template #压力净收益="{row}"><span :class="tone(row.stress)">{{ percent(row.stress) }}</span></template>
      <template #去三笔="{row}"><span :class="tone(row.trimmed)">{{ percent(row.trimmed) }}</span></template>
      <template #达标月="{row}">{{ row.hits }} / {{ row.months }}</template>
    </DataList>
    <div v-if="breakdown" class="capital" aria-label="强中择优盈亏拆分">
      <h3>强中择优 · 盈亏拆分（元）</h3>
      <div class="totals"><span>账户</span><span>已实现</span><span>持仓浮动</span><span>净盈亏</span></div>
      <div v-for="row in breakdown" :key="row.name" class="totals">
        <span>{{ row.name }}</span>
        <span :class="tone(row.settled)">{{ money.format(row.settled) }}</span>
        <span :class="tone(row.open)">{{ money.format(row.open) }}</span>
        <b :class="tone(row.settled + row.open)">{{ money.format(row.settled + row.open) }}</b>
      </div>
      <p>标准回测中，盈利最高的三笔合计 {{ money.format(records[period].learned.top3!) }} 元。</p>
    </div>
    <div class="rules">
      <p>三组均以 4 万元单仓回放，隔季不买。退出时遇停牌或触及估算涨跌停，顺延至下一个可卖日开盘。撮合规则与旧回测不同，日线结果不能代替盘中成交和手动退出。</p>
      <p>去三笔指剔除盈利最高的三笔信号后重跑。压力净收益将买卖费率从 0.08% 和 0.13% 提至 0.18% 和 0.23%。未平仓按扣费估值计入净收益，胜率只计平仓。</p>
      <p>加速盈利按笔统计，买入日起三个交易日内持仓收盘涨幅曾达 5%，且最终扣费盈利。达标月为月净收益达到 30% 的月份数 / 完整月数。</p>
    </div>
  </div>
</template>

<style scoped>
.strength { font-variant-numeric:tabular-nums }
.window { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px }
.window span,.rules,small { font-size:13px; color:var(--muted) }
.window button { font-size:13px }
p { line-height:1.7 }
.strength > p { margin:10px 0 }
strong { color:var(--ink) }
small { display:block; font-size:12px; margin-top:2px }
.capital { padding:12px 16px; margin-top:8px; border-radius:8px; background:var(--tint); font-size:13px }
.capital h3 { color:var(--ink); font-weight:600; font-size:14px; margin:0 0 6px }
.totals { display:grid; grid-template-columns:1fr repeat(3,1.2fr); gap:6px; text-align:right; padding:3px 0 }
.totals span:first-child { text-align:left }
.totals:first-of-type,.capital p { color:var(--muted) }
.capital p { margin:6px 0 0 }
.rules { display:grid; gap:4px; margin-top:10px }
@media(min-width:601px) {
  .strength :deep(td),.strength :deep(th) { padding-inline:6px }
}
@media(max-width:600px) {
  .capital { font-size:12px; padding:10px 8px }
  .totals { gap:2px; grid-template-columns:auto repeat(3,minmax(max-content,1fr)) }
  .periods { width:100% }
  .window button { padding:6px 3px; flex:1; font-size:12px }
  small { display:inline; margin-left:8px }
}
@media(max-width:374px) {
  .totals { grid-template-columns:repeat(3,1fr) }
  .totals span:first-child { grid-column:1 / -1 }
  .totals:first-of-type span:first-child { display:none }
}
</style>
