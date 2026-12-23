<script setup lang="ts">
/** 方法回测只读已发布的同口径对照，不运行训练，也不切换模拟账户计划。 */
import { computed, onMounted, ref } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import DataList from '@/DataList.vue'
import { communityPatterns } from '@/FlowPatterns.vue'
import PanelDialog from '@/PanelDialog.vue'
import GoalReview, { type GoalReport } from '@/GoalReview.vue'
import ForwardReview from '@/ForwardReview.vue'
import StrengthReview, { completeStrength, type StrengthReport } from '@/StrengthReview.vue'
import type { FillReview, PatternKey } from '@/flow'
import { api, percent, tone } from '@/market'
import { intradayTriggers } from '@/paper'

const props = defineProps<{ backtest?: FillReview | null, openStrength?: boolean, openGoals?: boolean }>()
defineEmits<{ close: [] }>()

type Method = 'flow' | PatternKey
type Period = '2017' | '2024'
interface AccountResult {
  /** 收益、胜率、回撤已经是百分数，无需再乘以 100。 */
  total: number
  win: number | null
  drawdown: number
  stress: number
  trimmed: number
  closed: number
  signals: number
  candidates: number
}
/** 单独从年初空仓重启，金额为元，收益和占比为百分数。 */
interface YearRisk {
  year: '2026'
  total: number
  stress: number
  trimmed: number
  drawdown: number
  win: number
  closed: number
  payoff: number
  fees: number
  top3_share: number
  streak: number
  streak_loss: number
}
/** 各窗口单独核验，完整月与事后可确认的启动机会使用不同分母。 */
interface SelectionAudit {
  months: number
  hits: number
  positive: number
  month_median: number
  worst_month: number
  random_median: number
  ahead: number
  trials: number
  opportunities: number
  captured: number
  occupied: number
  free_rank_miss: number
  free_unfilled_hit: number
  locked_exits: number
  locked_net: number
}
interface Review {
  goals?: GoalReport | null
  strength?: StrengthReport | null
  diagnostics?: Partial<Record<Period | '2026', SelectionAudit>> | null
  latest_year?: YearRisk | null
  revision: 'community-44'
  end: '2026-12-17'
  segments: Record<Period, Record<Method, AccountResult>>
}
interface Row extends AccountResult {
  method: Method
  name: string
}

const methods: Method[] = ['flow', 'nr7', 'contraction', 'pullback']
const period = ref<Period>('2024')
const view = ref<'year' | 'compare' | 'strength' | 'goals' | 'forward'>('compare')
const yuan = new Intl.NumberFormat('zh-CN', { minimumFractionDigits:2, maximumFractionDigits:2 })
const report = ref<Review | null>(null)
const loading = ref(true)
const failed = ref(false)
const segment = computed(() => report.value?.segments[period.value])
const yearRisk = computed(() => report.value?.latest_year)
const strength = computed(() => {
  const records = report.value?.strength
  return completeStrength(records) ? records : null
})
const audit = computed(() => {
  if (view.value === 'goals' || view.value === 'forward' || view.value === 'strength') return
  return report.value?.diagnostics?.[view.value === 'year' ? '2026' : period.value]
})
function compare(next: Period) {
  view.value = 'compare'
  period.value = next
}
const rows = computed<Row[]>(() => {
  const current = segment.value
  if (!current) return []
  return methods.map(method => ({
    method,
    name: method === 'flow' ? '量价择强' : communityPatterns[method].name,
    ...current[method],
  }))
})
const fields = {
  方法: (row: Row) => row.name,
  累计净收益: (row: Row) => row.total,
  平仓胜率: (row: Row) => row.win,
  最大回撤: (row: Row) => row.drawdown,
  压力净收益: (row: Row) => row.stress,
  去三笔净收益: (row: Row) => row.trimmed,
  平仓笔数: (row: Row) => row.closed,
}

async function load() {
  loading.value = true
  failed.value = false
  try {
    const result = await api<Review | null>('flow/pattern-review')
    if (result && (result.revision !== 'community-44' || result.end !== '2026-12-17'
      || methods.some(method => !result.segments?.['2017']?.[method] || !result.segments?.['2024']?.[method]))) {
      throw new Error('回测摘要不完整')
    }
    report.value = result
    if (props.openGoals) view.value = 'goals'
    else view.value = props.openStrength && strength.value ? 'strength' : result?.latest_year && !props.backtest ? 'year' : 'compare'
  } catch {
    failed.value = true
    report.value = null
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<template>
  <PanelDialog title="方法回测" :width="922" @close="$emit('close')">
    <div class="review">
      <p v-if="loading" role="status">正在读取回测结果…</p>
      <div v-else-if="!report || !segment" class="actions unavailable">
        <p v-if="failed" role="alert">回测结果读取失败，请重试。</p>
        <p v-else role="status">暂无已核验的回测结果。</p>
        <button type="button" @click="load"><RefreshCw :size="15"/>重新读取</button>
      </div>
      <template v-else>
        <template v-if="view==='compare'">
          <h3>本计划采用{{ intradayTriggers.flow }}</h3>
          <template v-if="backtest">
            <p>逆势补位 · 智能止盈　{{ backtest.start }} 至 {{ backtest.end }} · 4 万元单仓日线回测，累计净收益 {{ percent(backtest.total) }}，平仓胜率 {{ percent(backtest.win) }}，最大回撤 {{ percent(backtest.drawdown) }}。</p>
            <p>周收益 ≥ 40% 有 {{ backtest.week_hits }} / {{ backtest.weeks }} 周，月收益 ≥ 30% 有 {{ backtest.month_hits }} / {{ backtest.months }} 月。历史区间多次用于研究，模拟盘新自动持仓按日线结算退出。</p>
          </template>
          <h3>历史方法对照</h3>
          <p>下表比较原量价择强与三种形态，均未用于当前模拟计划。</p>
        </template>
        <div class="controls">
          <nav class="workspace-tabs" aria-label="回测区间">
            <button v-if="yearRisk" type="button" :aria-pressed="view==='year'" @click="view='year'">{{ yearRisk.year }} 原量价</button>
            <button type="button" :aria-pressed="view==='compare' && period==='2017'" @click="compare('2017')">2017–2023</button>
            <button type="button" :aria-pressed="view==='compare' && period==='2024'" @click="compare('2024')">2024–{{ report.end }}</button>
            <button v-if="report.goals || openGoals" type="button" :aria-pressed="view==='goals'" @click="view='goals'">收益目标</button>
            <button v-if="strength" type="button" :aria-pressed="view==='strength'" @click="view='strength'">强势回测</button>
            <button type="button" :aria-pressed="view==='forward'" @click="view='forward'">前瞻验证</button>
          </nav>
          <span v-if="view==='year' && yearRisk">{{ yearRisk.year }} 年初独立起算 · 截至 {{ report.end }}</span>
          <span v-else-if="view==='compare'">{{ segment.flow.signals }} 个信号日 · {{ segment.flow.candidates.toLocaleString('zh-CN') }} 条入围记录</span>
        </div>
        <ForwardReview v-if="view==='forward'"/>
        <template v-else-if="view==='goals'">
          <GoalReview v-if="report.goals" :records="report.goals" :end="report.end" :initial="openGoals || openStrength ? 'learned' : 'base'"/>
          <p v-else role="alert">未读到已核验的收益报告，请检查后端版本和实验 63 文件。</p>
        </template>
        <StrengthReview v-else-if="view==='strength' && strength" :records="strength" :end="report.end"/>
        <div v-else :class="{risk:view==='year'}" :aria-label="view==='year' ? '原量价年度回测' : undefined">
          <template v-if="view==='year' && yearRisk">
            <h3>量价择强 · 平仓 {{ yearRisk.closed }} 笔</h3>
            <dl>
              <div><dt>累计净收益</dt><dd :class="tone(yearRisk.total)">{{ percent(yearRisk.total) }}</dd></div>
              <div><dt>最大回撤</dt><dd>{{ percent(yearRisk.drawdown) }}</dd></div>
              <div><dt>平仓胜率</dt><dd>{{ yearRisk.win.toFixed(2) }}%</dd></div>
              <div><dt>盈亏比</dt><dd>{{ yearRisk.payoff.toFixed(2) }}</dd></div>
            </dl>
          </template>
          <div v-if="audit" role="group" class="audit" aria-label="量价择强目标与成交核对">
            <h3 v-if="view==='compare'">量价择强</h3>
            <div class="risk-row">
              <div>
                <strong>月净收益达到 30%</strong>
                <p>{{ audit.positive }} 个月盈利，月收益中位数 {{ percent(audit.month_median) }}，最差 {{ percent(audit.worst_month) }}。</p>
              </div>
              <b>{{ audit.hits }} / {{ audit.months }} 个完整月</b>
            </div>
            <div class="risk-row">
              <div>
                <strong>首名策略跑赢的随机组</strong>
                <p>同日入围股中随机选一只，交易规则不变。随机组累计净收益中位数 {{ percent(audit.random_median) }}。</p>
              </div>
              <b>{{ audit.ahead }} / {{ audit.trials.toLocaleString('zh-CN') }} 组</b>
            </div>
            <div class="risk-row">
              <div>
                <strong>抓住的启动机会</strong>
                <p>事后核对，{{ audit.occupied }} 天已有持仓，{{ audit.free_rank_miss }} 天空仓但首名未命中<template v-if="audit.free_unfilled_hit">，{{ audit.free_unfilled_hit }} 天选中未成交</template>。</p>
                <p>买入日起 3 个交易日内，持仓收盘涨幅曾达 5% 且最终扣费盈利，才算启动。</p>
              </div>
              <b>{{ audit.captured }} / {{ audit.opportunities }} 天</b>
            </div>
            <div v-if="audit.locked_exits" class="risk-row gap-note">
              <div>
                <strong>模拟盘无法照此卖出</strong>
                <p>回测有 {{ audit.locked_exits }} 笔在全天一字涨停时卖出。模拟盘会拦截，延后卖出的盈亏未知。</p>
              </div>
              <b>净贡献 {{ yuan.format(audit.locked_net) }} 元</b>
            </div>
          </div>
          <div v-if="view==='year' && yearRisk" class="risk-extra">
            <div class="risk-row">
              <div><strong>提高交易费用</strong><p>标准费用合计 {{ yuan.format(yearRisk.fees) }} 元。提高费率后重新计算净收益。</p></div>
              <b :class="tone(yearRisk.stress)">{{ percent(yearRisk.stress) }}</b>
            </div>
            <div class="risk-row">
              <div><strong>错过最大三笔盈利</strong><p>这三笔占全部盈利的 {{ yearRisk.top3_share.toFixed(2) }}%。跳过对应信号后，从年初重新撮合。</p></div>
              <b :class="tone(yearRisk.trimmed)">{{ percent(yearRisk.trimmed) }}</b>
            </div>
            <div class="risk-row">
              <div><strong>最长连续亏损</strong><p>按平仓顺序计算，最长连续亏损 {{ yearRisk.streak }} 笔。</p></div>
              <b>{{ yuan.format(-yearRisk.streak_loss || 0) }} 元</b>
            </div>
          </div>
        </div>
        <DataList v-if="view==='compare'" label="方法回测" :items="rows" :fields="fields" :identify="row=>row.method" :reset="period" mobile-sort>
          <template #方法="{ row }"><b :class="{main:row.method==='flow'}">{{ row.name }}</b></template>
          <template #累计净收益="{ row }"><b :class="tone(row.total)">{{ percent(row.total) }}</b></template>
          <template #平仓胜率="{ row }">{{ row.win == null ? '—' : row.win.toFixed(2)+'%' }}</template>
          <template #最大回撤="{ row }">{{ percent(row.drawdown) }}</template>
          <template #压力净收益="{ row }"><span :class="tone(row.stress)">{{ percent(row.stress) }}</span></template>
          <template #去三笔净收益="{ row }"><span :class="tone(row.trimmed)">{{ percent(row.trimmed) }}</span></template>
        </DataList>
        <div v-if="view==='compare' || view==='year'" class="notes">
          <p>每个时段都从 4 万元起算，同时最多持有一只股票。日线回测按次日开盘行情尝试成交，按规则退出。盘中模拟的实际买入时点和价格可能不同。</p>
          <p>历史区间已经反复研究。收益为扣费后累计值，不能当作年化收益或未来收益。标准买入和卖出费率分别为 0.08% 和 0.13%，压力测试提高至 0.18% 和 0.23%。</p>
          <p v-if="view==='compare'">去三笔净收益会剔除盈利最高的三笔交易信号，再从期初重新撮合。胜率只统计已平仓交易。</p>
        </div>
      </template>
    </div>
  </PanelDialog>
</template>

<style scoped>
.review { min-width:0; color:var(--nav); font-size:14px }
p { line-height:1.75 }
strong { color:var(--ink) }
strong, b { font-weight:600 }
.main { color:var(--accent) }
.unavailable, .controls { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap }
.controls { margin:12px 0 10px }
.controls:first-child { margin-top:0 }
.workspace-tabs { margin:0 }
.controls span, .notes { font-size:13px; color:var(--muted) }
.notes { display:grid; gap:4px; margin-top:12px }
.risk { font-variant-numeric:tabular-nums }
.audit h3, .risk h3 { font-size:16px; color:var(--ink); margin:12px 0 10px }
.risk dl { display:grid; grid-template-columns:repeat(4, 1fr); gap:12px; margin:0 0 6px; padding:16px; border-radius:8px; background:var(--tint) }
.risk dt, .risk-row p { color:var(--muted); font-size:13px }
.risk dd { font-weight:600; margin:3px 0 0; font-size:19px }
.risk-row { display:flex; justify-content:space-between; align-items:center; padding:9px 0; gap:12px; border-bottom:1px solid var(--grid) }
.risk-row b { flex:none; font-size:15px }
.risk-row p { margin-top:3px }
.audit { font-variant-numeric:tabular-nums }
.review > :not(.risk) > .audit { margin-bottom:16px }
.audit .risk-row > div { max-width:72% }
.gap-note strong, .gap-note b { color:var(--amber) }
.review :deep(table) { font-variant-numeric:tabular-nums }
.review :deep(td), .review :deep(th) { padding:12px 10px }
.review :deep(td:first-child), .review :deep(th:first-child) { text-align:left }
@media(max-width:820px) {
  .review :deep(td), .review :deep(th) { padding-inline:6px }
}
@media(max-width:600px) {
  .review { font-size:13px }
  .controls { margin:12px 0 8px }
  .workspace-tabs { display:grid; width:100%; grid-template-columns:repeat(2,minmax(0,1fr)) }
  .workspace-tabs button { padding:7px 6px; font-size:12px }
  .workspace-tabs button:last-child:nth-child(odd) { grid-column:1 / -1 }
  .risk dl { grid-template-columns:repeat(2,1fr) }
  .risk-row { align-items:flex-start }
  .risk-row b { font-size:14px }
  .audit .risk-row { display:grid; grid-template-columns:1fr auto; gap:4px }
  .audit .risk-row > div { display:contents }
  .audit .risk-row b { grid-column:2; grid-row:1; text-align:right }
  .audit .risk-row p { grid-column:1/-1; margin:0 }
  .audit .gap-note b { font-size:13px }
  @media(max-width:375px) { .audit .gap-note b { grid-row:auto; grid-column:1/-1; text-align:left } }
  .review :deep(.mobile-sort) { padding-inline:0 }
  .review :deep(thead) { display:none }
  .review :deep(tr) { display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:7px 5px; padding:11px 0; border-top:1px solid var(--grid) }
  .review :deep(td) { text-align:left; padding:0; border:0 }
  .review :deep(td:first-child) { grid-column:1/-1; font-size:14px }
  .review :deep(td:not(:first-child))::before { content:attr(data-field); display:block; margin-bottom:2px; font-size:12px; color:var(--muted) }
}
</style>
