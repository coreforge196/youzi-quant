<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
/** 按当前信号日展示池子来源、去重、核验和每只股票的第一项排除原因。 */
import { computed, ref, watch } from 'vue'
import Pagination from '@/Pagination.vue'
import SortMenu from '@/SortMenu.vue'
import SortLabel from '@/SortLabel.vue'
import { useSorting } from '@/sorting'
import { usePagination } from '@/pagination'
import { Search, X } from 'lucide-vue-next'
import { api, type Selection } from '@/market'

interface PoolEntry {
  code: string
  name: string
  dates: string[]
  state: '入选' | '未入选' | '待核验'
  rank: number | null
  reason: string
}
interface Explanation {
  date: string
  restored: boolean
  days: { date: string, count: number }[]
  rows: PoolEntry[]
}

/** 两批均为实际归档，比较只读严格早于当前信号日的上一份记录。 */
const props = defineProps<{ record: Selection, previous?: Selection }>()
defineEmits<{ close: [], pick: [code: string] }>()
const info = ref<Explanation>()
const error = ref('')
const search = ref('')
const filter = ref('')
const entries = computed(() => info.value?.rows ?? [])
const total = computed(() => info.value?.days.reduce((sum, row) => sum + row.count, 0) ?? 0)
const differences = computed(() => {
  const before = props.previous
  if (!before || before.date >= props.record.date) return
  const prior = new Set(before.picks.map(p => p.code))
  const kept = props.record.picks.filter(p => prior.has(p.code)).length
  return { kept, added: props.record.picks.length - kept, removed: prior.size - kept }
})
const reasons = computed(() => {
  const counts = new Map<string, number>()
  for (const row of entries.value) {
    if (row.reason) counts.set(row.reason, (counts.get(row.reason) ?? 0) + 1)
  }
  return Array.from(counts).sort((a,b) => b[1] - a[1])
})
const matches = computed(() => entries.value.filter(row =>
  (row.name + row.code).includes(search.value.trim())))
const filtered = computed(() => matches.value.filter(row =>
  !filter.value || row.state === filter.value || row.reason === filter.value))

const { sorted, order, sort } = useSorting(() => filtered.value, {
  股票: r => r.name, 进入涨停池日期: r => r.dates.at(-1), 结果: r => r.state, 原因或排名: r => r.rank ?? r.reason
})
const { rows, pager } = usePagination(() => sorted.value, [order, search, filter, () => props.record.id])

function chooseFilter(value: string) {
  filter.value = value
  search.value = ''
}

watch(() => props.record.id, async (batch, _, cleanup) => {
  let stale = false
  cleanup(() => { stale = true })
  info.value = undefined
  error.value = ''
  chooseFilter('')
  try {
    const response = await api<Explanation>('records/' + batch + '/explanation')
    if (!stale) info.value = response
  } catch (e) {
    if (!stale) error.value = String(e)
  }
}, { immediate: true })
</script>

<template>
  <section class="explanation" aria-label="筛选明细">
    <div class="title">
      <h2>{{ record.date }} 筛选明细</h2>
      <button aria-label="收起筛选明细" @click="$emit('close')"><X :size="18"/></button>
    </div>
    <p>强势回调规则先找近期涨停、此前涨幅较大且成交活跃的股票，再筛选当日小幅回落的股票。只检查此前 5 个交易日的东方财富涨停池，保留 00、60 开头的沪深主板股票，排除科创板、创业板、ST、退市标记和同日冲突记录。</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="!info">正在读取该批次的原始记录…</p>
    <template v-else>
      <div class="sources">
        <span v-for="item in info.days" :key="item.date">{{ item.date.slice(5) }} <b>{{ item.count }} 只</b></span>
        <strong>{{ total }} 条记录，跨日去重后 {{ record.total }} 只</strong>
      </div>
      <p v-if="differences && previous">与上期 {{ previous.date }} 的 {{ previous.picks.length }} 只入选股相比，本期新入选 {{ differences.added }} 只，保留 {{ differences.kept }} 只，移出 {{ differences.removed }} 只。</p>
      <p>系统核对简称和涨停价，要求至少一次涨停可核实。股票须有 90 个自然日前的交易记录，近 10 个交易日连续成交，收盘价{{ record.price_band ? '在 '+record.price_band.join('～')+' 元之间（含两端）' : '不低于 2 元' }}。近 5 日平均成交额至少 1 亿元，此前 5 日涨幅至少 8%，选股日下跌 1% 至 5%。</p>
      <div class="pool">
        <div>
          <h3>排除原因</h3>
          <p>每只只记第一项原因。{{ info.restored ? '本期按原始快照复算，已与归档名单核对。' : '' }}</p>
          <button v-for="[reason,n] in reasons" :key="reason" class="cause"
            :aria-pressed="filter===reason" @click="chooseFilter(filter===reason ? '' : reason)">
            {{ reason }}<b>{{ n }} 只</b>
          </button>
          <p v-if="!reasons.length">本期没有被排除的股票。</p>
        </div>
        <div>
          <div class="filters">
            <SortMenu :sort="sort"/>
            <SelectField>
              <select aria-label="筛选结果" v-model="filter">
                <option value="">全部 {{ record.total }} 只</option>
                <option value="入选">入选 {{ record.picks.length }} 只</option>
                <option value="未入选">未入选 {{ record.valid-record.picks.length }} 只</option>
                <option value="待核验">待核验 {{ record.total-record.valid }} 只</option>
                <option v-for="[reason] in reasons" :value="reason" :key="reason">{{ reason }}</option>
              </select>
            </SelectField>
            <label class="search">
              <Search :size="15"/>
              <input v-model="search" aria-label="查找池内股票" placeholder="查股票名称或代码" @input="filter=''">
            </label>
          </div>
          <div v-if="filtered.length" class="table-wrap" :key="pager.page+':'+pager.size">
            <table>
              <thead><tr><th v-for="label in sort.labels" :key="label"><SortLabel :sort="sort" :label="label"/></th></tr></thead>
              <tbody>
                <tr v-for="row in rows" :key="row.code">
                  <td>{{ row.name }} <small>{{ row.code }}</small></td>
                  <td>{{ row.dates.map(day => day.slice(5)).join('、') }}</td>
                  <td>{{ row.state }}</td>
                  <td>
                    <button v-if="row.rank" @click="$emit('pick', row.code)">第 {{ row.rank }} 名 · 查看依据</button>
                    <span v-else>{{ row.reason }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else-if="search && !matches.length">本期股票池中查不到该代码或名称。池外股票未进入本次筛选。</p>
          <p v-else>当前条件下没有股票。</p>
          <Pagination :pager="pager" label="筛选明细"/>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.explanation { padding:18px 22px; margin-bottom:16px; font-size:13px }
.title,.sources,.filters,.cause { display:flex; align-items:center; gap:12px; flex-wrap:wrap }
.title,.cause { justify-content:space-between }
h3 { margin:0; font-size:15px }
p { margin:10px 0; color:var(--muted); line-height:1.75 }
.sources { padding:12px; background:var(--tint); border-radius:7px; gap:10px 22px; color:var(--muted) }
.sources b { color:var(--ink); margin-left:4px }
.sources strong { color:var(--accent) }
.pool { display:grid; grid-template-columns:minmax(255px,28%) minmax(0,1fr); gap:22px; border-top:1px solid var(--border); padding-top:16px }
.cause { width:100%; text-align:left; padding:9px; border-radius:5px }
.cause:hover,.cause[aria-pressed=true] { color:var(--accent); background:var(--soft) }
.filters { margin-bottom:10px }
select { padding:7px 10px; border:1px solid var(--border); border-radius:7px; max-width:100% }
.search { flex:1; min-width:155px; max-width:300px }
.table-wrap { max-height:280px }
th { background:var(--tint); position:sticky; top:0 }
th,td { padding:8px 10px }
small { color:var(--muted); font-size:12px }
@media(max-width:1060px) {
  .pool { grid-template-columns:minmax(0,1fr); gap:12px }
  .explanation { padding:14px }
  .filters { gap:6px }
}
@media(max-width:650px) {
  table, tbody { display:block }
  thead { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%) }
  tr { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:4px; padding:10px 0; border-bottom:1px solid var(--border) }
  td { border:0; padding:0; white-space:normal; text-align:left }
  td:first-child { font-weight:600 }
  td:nth-child(2) { grid-area:2/1/3/3; color:var(--muted); font-size:12px }
  td:nth-child(2)::before { content:'入池日期　' }
  td:last-child { grid-column:1/-1 }
  td button { margin-top:4px }
}
</style>
