<script setup lang="ts">
/** 市场择时只约束执行，所有通过初筛的股票都能查询个股条件。 */
import { computed, ref } from 'vue'
import { ChartNoAxesCombined, ListFilter, Search } from 'lucide-vue-next'
import DataList from '@/DataList.vue'
import SelectField from '@/SelectField.vue'
import FlowEvidence from '@/FlowEvidence.vue'
import { communityPatterns } from '@/FlowPatterns.vue'
import type { FlowCandidate, PatternKey } from '@/flow'
import { percent, tone } from '@/market'

const props = defineProps<{ startAll?: boolean, rows: FlowCandidate[], branch?:'strength'|'sector', day: string, breadth: number | null }>()
const inspected = ref<FlowCandidate>()
const query = ref('')
type Group = 'all' | 'strength' | FlowCandidate['state']
const hasStrength = computed(() => props.rows.some(row => row.strength != null))
const selected = ref<Group | undefined>(props.startAll ? 'all' : undefined)
const group = computed(() => selected.value ?? (props.branch ? (props.rows.some(row => row.state==='eligible') ? 'eligible' : 'all') : hasStrength.value ? 'strength' : 'all'))
const groups = computed(() => {
  const counts = { eligible:0, watch:0, filtered:0 }
  for (const row of props.rows) counts[row.state]++
  return [
    ...(hasStrength.value ? [{
      id:'strength' as const, name:'强势蓄势', count:props.rows.filter(row => row.strength?.matched).length,
    }] : []),
    { id:'all', name:'全部初筛', count:props.rows.length },
    { id:'eligible', name:'正式入选', count:counts.eligible },
    { id:'watch', name:'仅观察', count:counts.watch },
    { id:'filtered', name:'未通过', count:counts.filtered }
  ] as const
})
const withDesks = ref(false)
function changeGroup(next: Group) {
  if (group.value !== next) withDesks.value = false
  selected.value = next
}
const pattern = ref<PatternKey | 'all'>('all')
const matches = computed(() => {
  const text = query.value.trim().toLowerCase()
  return props.rows.filter(row => (group.value === 'strength' ? row.strength?.matched : group.value === 'all' || row.state === group.value)
    && (row.code + row.name).toLowerCase().includes(text))
})

const patterns = computed(() => (Object.keys(communityPatterns) as PatternKey[]).map(key => ({
  key, name:communityPatterns[key].name,
  count:matches.value.filter(row => row.patterns?.matched.includes(key)).length,
})))
const withinPattern = computed(() => {
  const key = pattern.value
  return key === 'all' ? matches.value : matches.value.filter(row => row.patterns?.matched.includes(key))
})

/** 榜单可能晚于收盘入库。只缩小当前查看范围，不进入分数或交易计划。 */
const deskRows = computed(() => {
  if (group.value !== 'strength' || !withinPattern.value.length
    || withinPattern.value.some(row => row.strength?.public_buy_days == null)) return null
  return withinPattern.value.filter(row => (row.strength?.public_buy_days ?? 0) > 0)
})
const filtered = computed(() => withDesks.value && group.value === 'strength' ? deskRows.value ?? [] : withinPattern.value)
const empty = computed(() => {
  if (withDesks.value) return '当前范围内没有可核对的活跃营业部买入记录，可取消筛选。'
  if (pattern.value !== 'all') return '当前范围内没有符合「'+communityPatterns[pattern.value].name+'」的股票'
  if (query.value) return '没有匹配的股票'
  return group.value === 'strength' ? '本次没有符合强势蓄势条件的股票，可切换到全部初筛查看原因。' : '本次没有符合该条件的股票'
})

function patternNames(keys: PatternKey[]) {
  return keys.map(key => communityPatterns[key].name).join('、')
}
const stateLabel = {eligible:'正式入选', watch:'仅观察', filtered:'未通过'}
const fields = {
  排名:(r:FlowCandidate)=>r.rank,
  股票:(r:FlowCandidate)=>r.name,
  收盘价:(r:FlowCandidate)=>r.price,
  涨跌幅:(r:FlowCandidate)=>r.change,
  行业上涨占比:(r:FlowCandidate)=>r.sector,
  趋势:(r:FlowCandidate)=>r.checks?.filter(Boolean).length,
  结果:(r:FlowCandidate)=>stateLabel[r.state],
  量价与筛选:(r:FlowCandidate)=>r.reason,
}
</script>

<template>
  <section class="pool" aria-label="量价选股明细">
    <div class="list-controls">
      <nav class="workspace-tabs" aria-label="筛选结果">
        <button v-for="item in groups" :key="item.id" :aria-pressed="group===item.id" @click="changeGroup(item.id)">
          {{ item.name }} <span>{{ item.count }}</span>
        </button>
      </nav>
      <SelectField v-if="rows.some(row => row.patterns)" class="pattern-filter">
        <select v-model="pattern" aria-label="筛选形态">
          <option value="all">全部形态</option>
          <option v-for="item in patterns" :key="item.key" :value="item.key">{{ item.name }} · {{ item.count }}</option>
        </select>
      </SelectField>
      <label class="search"><Search :size="16"/>
        <input v-model.trim="query" type="search" aria-label="搜索量价候选" placeholder="名称或代码"/>
      </label>
    </div>
    <div v-if="group==='strength'" class="scope">
      <button v-if="deskRows || withDesks" type="button" class="desk-filter" :aria-pressed="withDesks"
        :disabled="!withDesks && !deskRows?.length" @click="withDesks=!withDesks">
        <ListFilter :size="14"/>有活跃营业部买入记录<span v-if="deskRows">{{ deskRows.length }} 只</span>
      </button>
      <span v-if="withDesks">近 20 日公开买入榜，仅供当前复核，不参与量价排名和模拟买入。再次点击取消。</span>
      <span v-else>仅正式首名参与模拟核验。仅观察和未通过的股票不参与模拟买入。</span>
    </div>
    <DataList :key="day" label="量价候选" :items="filtered" :fields="fields" :identify="r=>r.code"
      :reset="[group,pattern,query,withDesks].join('/')" mobile-sort
      :empty="empty">
      <template #股票="{row}">
        <a :href="'#quotes?code='+row.code+'&day='+day" class="symbol">{{ row.name }}<small>{{ row.code }}</small></a>
      </template>
      <template #收盘价="{row}">{{ row.price.toFixed(2) }}</template>
      <template #涨跌幅="{row}"><span :class="tone(row.change)">{{ percent(row.change*100) }}</span></template>
      <template #行业上涨占比="{row}">{{ row.sector == null ? '—' : (row.sector*100).toFixed(1)+'%' }}</template>
      <template #趋势="{row}">{{ row.checks ? row.checks.filter(Boolean).length+' / 4' : '不足' }}</template>
      <template #结果="{row}"><b :class="row.state">{{ stateLabel[row.state] }}</b></template>
      <template #量价与筛选="{row}">
        <div v-if="row.strength" class="strength-line">
          <span v-if="withDesks">买入上榜 {{ row.strength.public_buy_days }} 天</span>
          <b v-if="row.strength.matched && group!=='strength'">强势蓄势</b>
          <template v-if="row.strength.amount5 > 0">
            <span>强势 {{ row.strength.active_days }} 天</span>
            <span>放量 {{ row.strength.burst_days }} 次</span>
            <span>行业 {{ row.strength.industry_rank == null ? '暂无排名' : row.strength.industry_rank+' / '+row.strength.industry_size }}</span>
          </template>
          <span v-else>缺少连续可比的 20 日行情</span>
        </div>
        {{ row.reason }}
        <small v-if="row.patterns?.matched.length" class="pattern-line">形态因子 · {{ patternNames(row.patterns.matched) }}</small>
      </template>
      <template #actions="{row}">
        <button type="button" class="chart-link" aria-haspopup="dialog" :aria-label="'分析'+row.name" @click="inspected=row">
          <ChartNoAxesCombined :size="15"/>分析
        </button>
      </template>
    </DataList>
  </section>
  <FlowEvidence v-if="inspected" :branch="branch" :row="inspected" :day="day" :breadth="breadth"
    :state="stateLabel[inspected.state]" @close="inspected=undefined"/>
</template>

<style scoped>
.pool { margin-top:18px }
.list-controls { display:flex; align-items:center; gap:10px; padding:14px 18px; flex-wrap:wrap }
.workspace-tabs { margin:0 }
.workspace-tabs button { padding:6px 11px; font-size:13px }
.workspace-tabs button[aria-pressed=true] { background:var(--soft); border-color:transparent; box-shadow:none }
.pattern-filter { margin-left:auto }
.search { flex:0 1 205px; max-width:100%; min-width:0 }
.workspace-tabs + .search { margin-left:auto }
.desk-filter { display:inline-flex; align-items:center; gap:6px; padding:5px 9px; font-size:13px; border:1px solid var(--border); border-radius:6px; color:var(--nav) }
.desk-filter[aria-pressed=true],.desk-filter:hover:not(:disabled) { color:var(--accent); border-color:var(--accent); background:var(--soft) }
.desk-filter span { color:var(--accent); font-weight:600 }
.scope { display:flex; align-items:center; flex-wrap:wrap; gap:8px 14px; margin:0; padding:0 18px 12px; color:var(--muted); font-size:13px; line-height:1.6 }
.strength-line { display:flex; flex-wrap:wrap; gap:0 10px; font-weight:500; color:var(--ink) }
.strength-line b { color:var(--accent) }
.strength-line span { white-space:nowrap }
.pattern-line { display:block; color:var(--muted); font-size:12px; margin-top:2px }
.search input { width:100%; min-width:0 }
.symbol { display:inline-grid; text-align:left; font-weight:600; color:var(--ink) }
.symbol small { color:var(--muted); font-size:12px; font-weight:400 }
.eligible { color:var(--accent) }
.watch { color:var(--amber) }
.filtered { font-weight:400; color:var(--muted) }
.pool .chart-link { font-weight:500; color:var(--accent); display:inline-flex; gap:4px; align-items:center; border:1px solid var(--border); border-radius:6px; padding:5px 9px }
.pool .chart-link:hover { text-decoration:none; background:var(--soft) }
.pool :deep([data-field="量价与筛选"]) { text-align:left; white-space:normal; min-width:160px; line-height:1.6; color:var(--nav) }
.pool :deep(th:nth-last-child(2)) { text-align:left }
.pool :deep(td), .pool :deep(th) { padding:11px 13px }
@media(max-width:1250px) {
  .pool :deep(td), .pool :deep(th) { padding-inline:8px }
}
@media(max-width:600px) {
  .list-controls { padding:10px 12px }
  .workspace-tabs { width:100%; display:grid; grid-auto-flow:column; grid-auto-columns:1fr; grid-template-columns:none; gap:2px }
  .workspace-tabs button { padding:5px 0; flex-direction:column; gap:1px; font-size:12px }
  .workspace-tabs span { font-size:14px }
  .scope { padding:0 12px 10px; font-size:12px }
  .pattern-filter { margin-left:0; max-width:52% }
  .search { margin:0; flex:1 }
  .search input { width:100% }
  .pool :deep(table thead) { display:none }
  .pool :deep(table tr) { display:grid; grid-template-columns:1fr 1fr 1fr; padding:12px; border-top:1px solid var(--border); align-items:center }
  .pool :deep(table td) { padding:4px 0; border:0; text-align:left; white-space:normal }
  .pool :deep([data-field=股票]) { grid-column:1; grid-row:1 }
  .pool :deep([data-field=结果]) { grid-column:2; grid-row:1 }
  .pool :deep(td:last-child) { grid-column:3; grid-row:1; text-align:right }
  .pool :deep(td[data-field]:not([data-field=股票],[data-field=结果],[data-field=量价与筛选]))::before {
    content:attr(data-field); display:block; color:var(--muted); font-size:12px
  }
  .pool :deep([data-field=量价与筛选]) { grid-column:1/-1 }
}
</style>
