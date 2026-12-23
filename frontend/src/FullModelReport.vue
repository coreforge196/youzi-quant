<script setup lang="ts">
/** 分开查看独立事件频率与四万元组合，避免用单笔最高收益推断账户回报。 */
import { computed, ref } from 'vue'
import { percent } from '@/market'
import DataList from '@/DataList.vue'
import type { RotationReport } from '@/RotationStudy.vue'
import type { AccountReport } from '@/WeeklyAccount.vue'

interface Trade {
  code: string
  signal: string
  entry: string
  exit: string
  held: number
  net: number
}
interface Tails {
  best: Trade | null
  worst: number | null
  closed: number
  between: number
  above: number
  skipped: number
}
interface Distribution extends Tails {
  hold: number
  pending: number
  missing: {code:string,signal:string}[]
  hits: Trade[]
}
interface Performance extends Tails {
  strategy: string
  hits?: Trade[]
  win: number | null
  annual: number | null
  drawdown: number
  total: number
  stress: boolean
  remaining: number
  goals?: {passed:boolean}
}
interface WindowResult {
  start: string
  end: string
  days: number
  results: Performance[]
  folds: {period:string, train:number, last_label:string, test:number, passed:number|null, highest:number|null, positives?:number}[]
}
interface Period {
  hold: number
  history: WindowResult
  recent: WindowResult | null
  current: {
    day: string
    train: number
    positives?: number
    last_label: string
    observations: {code:string,rank:number,price:number,score:number,factor:string,contribution:number}[]
  }
}
export interface FullReport {
  account?:AccountReport
  rotation?:RotationReport
  features: string[]
  samples: number
  periods: Period[]
  exploration?: Period
  events: Record<'history'|'recent',Distribution[]>
}
const props = defineProps<{ report: FullReport }>()
const panel = ref<'events'|'portfolio'>('portfolio')
const range = ref<'history'|'recent'>('history')
const selected = ref(1)
const stress = ref(false)
const period = computed(() => selected.value === 5 && props.report.exploration
  ? props.report.exploration : props.report.periods.find(p => p.hold === selected.value) ?? props.report.periods[0])
const exploratory = computed(() => period.value.hold === 5)
const sample = computed(() => period.value[range.value] ?? period.value.history)
const current = computed(() => period.value.current)
const events = computed(() => props.report.events[range.value])
const hits = computed(() => events.value
  .flatMap(e => e.hits.map(t => ({...t, hold:e.hold})))
  .sort((a,b) => b.net-a.net))
const groups = computed(() => sample.value.results.filter(g => g.stress === stress.value))
const captured = computed(() => groups.value.flatMap(g =>
  (g.hits??[]).map(t => ({...t, strategy:g.strategy}))))
const primary = computed(() => groups.value.find(g => g.strategy === '增强模型前三'))
function rate(item: Tails) {
  return item.closed ? 100*(item.between+item.above)/item.closed : null
}
function formatRate(item: Tails) {
  const value = rate(item)
  return value === null ? '—' : value.toFixed(3)+'%'
}
</script>

<template>
  <section class="comparison">
    <header>
      <div role="group" aria-label="验证区间">
        <button :aria-pressed="range==='history'" @click="range='history'">历史验证</button>
        <button v-if="period.recent" :aria-pressed="range==='recent'" @click="range='recent'">新增交易日</button>
      </div>
      <span>{{ sample.start }} 至 {{ sample.end }} · {{ sample.days }} 个交易日</span>
    </header>
    <div class="periods" role="group" aria-label="全候选分析">
      <button :aria-pressed="panel==='portfolio'" @click="panel='portfolio'">组合回测</button>
      <button :aria-pressed="panel==='events'" @click="panel='events'">单笔事件</button>
    </div>
    <template v-if="panel==='events'">
      <h3>单笔净收益达到 40% 的机会</h3>
      <p>2～10 元强势回调全候选逐笔观察。次日开盘尝试买入，到期收盘尝试卖出，遇停牌或跌停顺延。扣除标准费用，按已平仓笔数计算，各期限分开统计。这里包含模型未选中的股票。</p>
      <DataList label="单笔净收益分布" :items="events" :identify="e=>e.hold"
        :fields="{计划卖出:e=>e.hold,已平仓:e=>e.closed,'40%～80%':e=>e.between,'超过80%':e=>e.above,达标占比:rate,最高:e=>e.best?.net,最低:e=>e.worst,无法买入:e=>e.skipped,待确认:e=>e.pending,退出缺价:e=>e.missing.length}">
        <template #计划卖出="{row}">买入后第 {{ row.hold }} 日</template>
        <template #达标占比="{row}">{{ formatRate(row) }}</template>
        <template #最高="{row}">{{ percent(row.best?.net??null) }}</template>
        <template #最低="{row}">{{ percent(row.worst) }}</template>
      </DataList>
      <details v-if="hits.length">
        <summary>查看单笔达标明细 · {{ hits.length }} 条</summary>
        <DataList label="单笔达标明细" :items="hits" :identify="t=>t.signal+t.code+t.hold" :reset="range"
          :fields="{代码:t=>t.code,信号日:t=>t.signal,买入日:t=>t.entry,卖出日:t=>t.exit,计划交易日数:t=>t.hold,实际交易日数:t=>t.held,净收益:t=>t.net}">
          <template #净收益="{row}">{{ percent(row.net) }}</template>
        </DataList>
      </details>
      <p v-else>这段时间没有单笔净收益达到 40% 的已平仓候选。</p>
    </template>
    <template v-else>
      <header>
        <h3>4 万元组合对照</h3>
        <div role="group" aria-label="计划持有期">
          <button v-for="p in report.periods" :key="p.hold" :aria-pressed="selected===p.hold" @click="selected=p.hold">
            买入后第 {{ p.hold }} 日卖出
          </button>
          <button v-if="report.exploration" :aria-pressed="exploratory" @click="selected=5">第 5 日 · 40% 探索</button>
        </div>
        <div role="group" aria-label="组合费用">
          <button :aria-pressed="!stress" @click="stress=false">标准费用</button>
          <button :aria-pressed="stress" @click="stress=true">压力费用</button>
        </div>
      </header>
      <p v-if="exploratory" class="warning">训练目标为买入后第 5 个交易日退出时净收益至少 40%。此期限在查看历史分布后选定，仅作探索。正样本很少，模型分不能解读为涨幅或命中概率。</p>
      <div v-if="primary" class="focus">
        <strong>增强模型前三</strong>
        <span>胜率 <b>{{ primary.win===null?'—':primary.win.toFixed(2)+'%' }}</b></span>
        <span>{{ primary.annual===null?'区间收益':'组合年化' }} <b>{{ percent(primary.annual??primary.total) }}</b></span>
        <span>最大回撤 <b>{{ percent(primary.drawdown) }}</b></span>
        <strong>{{ primary.annual===null?'不足 242 日，未年化':!primary.goals?'旧报告未核验周月目标':primary.goals.passed?'完整周月均达标':'周月目标未全部达标' }}</strong>
      </div>
      <p>每天最多选三只，每只最多三分之一仓位，最多同时持有三只。买卖费率为 {{ stress?'0.18% 和 0.23%':'0.08% 和 0.13%' }}。周目标 ≥ 40%，月目标 ≥ 30%，年化仅作统计。单笔达标须净收益至少 40%。<template v-if="!exploratory">本组模型训练目标为扣费后盈利。</template></p>
      <DataList label="全候选组合对照" :items="groups" :identify="g=>g.strategy" :reset="range+selected+stress"
        :fields="{排序方案:g=>g.strategy,平仓:g=>g.closed,胜率:g=>g.win,区间收益:g=>g.total,组合年化:g=>g.annual,最大回撤:g=>g.drawdown,单笔达标:g=>g.between+g.above,达标占比:rate,最高单笔:g=>g.best?.net,最低单笔:g=>g.worst,持仓:g=>g.remaining}">
        <template #胜率="{row}">{{ row.win===null?'—':row.win.toFixed(2)+'%' }}</template>
        <template #区间收益="{row}">{{ percent(row.total) }}</template>
        <template #组合年化="{row}">{{ percent(row.annual) }}</template>
        <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
        <template #达标占比="{row}">{{ formatRate(row) }}</template>
        <template #最高单笔="{row}">{{ percent(row.best?.net??null) }}</template>
        <template #最低单笔="{row}">{{ percent(row.worst) }}</template>
      </DataList>
      <details v-if="captured.length">
        <summary>查看各组合实际达标交易 · {{ captured.length }} 笔</summary>
        <DataList label="组合达标明细" :items="captured" :identify="t=>t.strategy+t.code+t.signal" :reset="range+selected+stress"
          :fields="{排序方案:t=>t.strategy,代码:t=>t.code,信号日:t=>t.signal,买入日:t=>t.entry,卖出日:t=>t.exit,实际交易日数:t=>t.held,净收益:t=>t.net}">
          <template #净收益="{row}">{{ percent(row.net) }}</template>
        </DataList>
      </details>
      <p v-else>所选组合均未出现单笔净收益达到 40% 的交易。</p>
      <details>
        <summary>{{ exploratory?'训练分期与正样本':'训练分期与 55 分门槛' }}</summary>
        <p>增强模型在六项量价指标上增加{{ report.features.slice(6).join('、') }}。<template v-if="!exploratory">同名额组按每日通过门槛的数量取原排序。</template><template v-else>未设分数门槛，零正样本的验证段跳过。</template>训练样本退出日必须早于验证段。</p>
        <DataList label="全候选训练分期" :items="sample.folds" :identify="f=>f.period" :reset="range+selected"
          :fields="{验证段:f=>f.period,样本:f=>f.train,正样本:f=>f.positives,最后标签:f=>f.last_label,测试候选:f=>f.test,前三过线:f=>f.passed,最高分:f=>f.highest}">
          <template #最高分="{row}">{{ row.highest?.toFixed(2)??"—" }}</template>
        </DataList>
      </details>
      <details>
        <summary>研究评分（{{ current.day }}）</summary>
        <p>共 {{ report.samples.toLocaleString() }} 条信号，买入后第 {{ selected }} 日退出模型使用 {{ current.train.toLocaleString() }} 条已完成样本<template v-if="current.positives!==undefined">，其中正样本 {{ current.positives }} 条</template>，标签截至 {{ current.last_label }}。模型分未经概率校准，贡献为 SHAP 原始值。仅供研究，不参与自动买入。</p>
        <DataList label="全候选最新评分" :items="current.observations" :identify="o=>o.code" :reset="selected"
          :fields="{代码:o=>o.code,收盘价:o=>o.price,模型分:o=>o.score,原排序:o=>o.rank,主要影响:o=>o.factor,贡献:o=>o.contribution}">
          <template #模型分="{row}">{{ row.score.toFixed(2) }}</template>
          <template #贡献="{row}">{{ row.contribution.toFixed(3) }}</template>
        </DataList>
      </details>
    </template>
  </section>
</template>
<style scoped>
.comparison { font-variant-numeric:tabular-nums }
.periods { margin:10px 18px 14px; width:fit-content; flex-wrap:wrap }
header,.focus,header [role=group] { display:flex; flex-wrap:wrap; gap:10px; align-items:center }
header,.focus { padding:12px 18px; gap:16px; color:var(--muted); font-size:13px }
header { border-top:1px solid var(--border) }
h3 { margin:16px 18px 10px; font-size:16px; color:var(--ink) }
header h3 { margin:0 auto 0 0 }
p { margin:10px 18px 14px; font-size:13px; color:var(--muted); line-height:1.7 }
header button { border:1px solid var(--border); border-radius:7px; padding:7px 11px; font-weight:600; color:var(--nav) }
header button:hover { color:var(--accent) }
button[aria-pressed=true] { background:var(--soft); color:var(--accent); border-color:currentColor }
.focus { background:var(--tint); gap:20px }
.warning { background:var(--warm); color:var(--amber); padding:10px; border-radius:6px }
.focus b,.focus strong:first-child { color:var(--ink); font-size:16px }
.focus strong:last-child { color:var(--amber) }
summary { padding:14px 18px; cursor:pointer; color:var(--accent); font-size:14px }
details { margin-bottom:12px }
</style>
