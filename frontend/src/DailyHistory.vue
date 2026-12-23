<script setup lang="ts">
import QuoteView from '@/QuoteView.vue'
import { Search, CalendarDays, Database, RefreshCw, ChevronLeft, ChevronRight } from 'lucide-vue-next'
import DateField from '@/DateField.vue'
/** 独立查看完整历史快照中的股票，允许查询未入选标的和退市前行情。 */
import { computed, onMounted, ref, watch } from 'vue'
import Pagination from '@/Pagination.vue'
import SortLabel from '@/SortLabel.vue'
import { useSorting } from '@/sorting'
import { usePagination } from '@/pagination'
import { api } from '@/market'
import type { OfficialList } from '@/flow'

/** 任务执行结束后刷新数据范围，保留用户输入的代码和日期。 */
const props = defineProps<{ running: boolean, official?:OfficialList, hash?:string }>()
defineEmits<{ update: [] }>()
interface Session {
  day: string
  ready: boolean
  expected?: number
  received?: number
  suspended?: number
  missing?: number
  conflicts?: number
  st?: number
  star?: number
  growth?: number
  samples?: string[]
}
interface Coverage {
  sessions?: Session[]
  frozen?: string
  extra_bars?: number
  pending?: number
  full: boolean
  downloaded: number
  first?: string
  last?: string
  stocks?: number
  bars?: number
}
const info = ref<Coverage>()
const sessions = computed(() => info.value?.sessions?.slice().reverse() ?? [])
const { sorted, order, sort } = useSorting(() => sessions.value, {
  交易日: r => r.day, 状态: r => r.ready ? 2 : r.expected ? 1 : 0, 应到: r => r.expected, 已到: r => r.received,
  停牌: r => r.suspended, 缺失: r => r.missing, 冲突: r => r.conflicts, '主板 ST': r => r.st, 科创板: r => r.star, 创业板: r => r.growth
})
const { rows, pager } = usePagination(() => sorted.value, [order])
const latest = computed(() => sessions.value.find(item => item.ready))
const error = ref('')
const code = ref('')
const day = ref('')
const basis = ref<number>()
const active = ref<{code: string, day: string, basis?:number, name?:string}>()

const tabs = { entry:'买点分析', holding:'持有与退出', technical:'技术指标', similar:'相似走势', data:'日线数据' }
type QuoteTab = keyof typeof tabs
const params = computed(() => new URLSearchParams((props.hash ?? location.hash).split('?')[1]))
const tab = computed<QuoteTab>(() => {
  const key = params.value.get('tab')
  return key && Object.hasOwn(tabs, key) ? key as QuoteTab : 'entry'
})
const maintenance = computed(() => tab.value === 'data')
function tabLink(key: QuoteTab) {
  const query = new URLSearchParams()
  if (active.value) {
    query.set('code', active.value.code)
    query.set('day', active.value.day)
  }
  if (key !== 'entry') query.set('tab', key)
  return '#quotes' + (query.size ? '?' + query : '')
}
const validation=ref('')
const listName = computed(()=>props.official?.daily ? '每日推荐' : '正式入选')
const picked = computed(()=>props.official?.day===day.value ? props.official.items : [])
const index = computed(()=>picked.value.findIndex(r=>r.code===active.value?.code))
const last = computed(()=>latest.value?.day ?? info.value?.last ?? '')
const origin = ref('')
const queryInput = ref<HTMLInputElement>()

function query(source='') {
  validation.value=''
  if (!/^[0-9]{6}$/.test(code.value)) {
    validation.value='请输入六位股票代码'
    queryInput.value?.focus()
    return
  }
  if (!day.value || day.value > last.value || day.value < (info.value?.first ?? '')) {
    validation.value='请选择可查询范围内的截止日'
    return
  }
  if (basis.value != null && (Number(basis.value) < 0 || !Number.isFinite(Number(basis.value)))) {
    validation.value='持仓成本不能为负数'
    return
  }
  origin.value=source
  active.value={code:code.value,day:day.value,basis:basis.value || undefined,name:picked.value.find(r=>r.code===code.value)?.name}
  if (props.hash && location.hash.startsWith('#quotes') && !maintenance.value) {
    window.history.replaceState(null, '', tabLink(tab.value))
  }
}

function submitQuery() {
  query()
  if (!validation.value && basis.value && !maintenance.value && tab.value !== 'holding') {
    location.hash = tabLink('holding')
  }
}

function choose(offset:number) {
  const rows=picked.value
  if (!rows.length) return
  const next=index.value<0 ? (offset<0 ? rows.length-1 : 0) : (index.value+offset+rows.length)%rows.length
  code.value=rows[next].code
  basis.value=undefined
  query(listName.value)
}

watch([last,params],()=>{
  if (!info.value?.full || !last.value) return
  const link = params.value
  const symbol = link.get('code')
  const date = link.get('day')
  if (symbol && /^[0-9]{6}$/.test(symbol) && date && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
    if (active.value?.code === symbol && active.value.day === date) return
    if (symbol !== active.value?.code) basis.value = undefined
    code.value = symbol
    day.value = date
    query()
    return
  }
  if (maintenance.value || code.value || active.value) return
  const recent=sessionStorage.getItem('quote-last')
  if (recent && /^[0-9]{6}$/.test(recent)) {
    code.value=recent
    query('上次查看')
  }
})

async function refresh() {
  try {
    const response = await api<Coverage>('coverage')
    const follow = !day.value || day.value===last.value
    info.value = response
    if (follow) {
      day.value = last.value
      if (active.value && active.value.day!==day.value && active.value.code===code.value) query()
    }
    error.value = ''
  } catch {
    error.value = '无法读取完整日线库，请核对文件和校验结果。'
  }
}

watch(() => props.running, active => { if (!active) refresh() })
onMounted(refresh)
</script>

<template>
  <div class="quotes-desk">
    <nav class="workspace-tabs" aria-label="个股行情视图">
      <a v-for="(label,key) in tabs" :key="key" :href="tabLink(key)" :aria-current="tab===key?'page':undefined">{{ label }}</a>
    </nav>
    <div class="actions" v-if="error || !info || !info.full">
      <span v-if="error" role="alert">{{ error }}</span>
      <span v-else-if="!info">正在核对行情范围…</span>
      <span v-else>请到<a href="#settings?tab=data">系统设置的数据维护</a>下载历史日线库，已下载 {{ (info.downloaded / 1e6).toFixed(1) }} MB。</span>
      <button v-if="error || info" @click="refresh">刷新状态</button>
    </div>
    <template v-else>
      <section v-show="maintenance" class="panel maintenance">
        <div class="heading">
          <h2><Database :size="18"/>沪深日线</h2>
          <div class="actions">
            <button @click="refresh"><RefreshCw :size="15"/>刷新状态</button>
            <button :disabled="running" class="primary" @click="$emit('update')">增量更新</button>
          </div>
        </div>
      <p>增量更新只补齐历史库之后的收盘行情，供选股、走势分析和模拟结算共用。<a href="#tasks">设置自动更新</a> · <a href="#screener?strategy=momentum">查看盘中行情</a></p>
      <p>原始快照 {{ info.first }} 至 {{ info.frozen ?? info.last }}，共 {{ info.bars?.toLocaleString() }} 条。新增已核验 {{ info.extra_bars?.toLocaleString() ?? 0 }} 条。</p>
      <div class="dates">
        <span>最新核验 <b>{{ latest?.day ?? info.last }}</b></span>
        <span>主板可筛选至 <b>{{ info.last }}</b></span>
        <span v-if="info.pending">待补齐 <b>{{ info.pending }} 个交易日</b></span>
      </div>
      <p v-if="latest">最近核验日的 {{ latest.received }} 只股票中，主板 ST {{ latest.st }} 只、科创板 {{ latest.star }} 只、创业板 {{ latest.growth }} 只。以上股票均不参与主板选股。</p>
      <details v-if="sessions.length" open>
        <summary>逐日核验明细 · {{ sessions.length - (info.pending ?? 0) }} / {{ sessions.length }} 个交易日</summary>
        <div class="table-wrap" :key="pager.page+':'+pager.size">
          <table>
            <thead><tr><th v-for="label in sort.labels" :key="label"><SortLabel :sort="sort" :label="label"/></th></tr></thead>
            <tbody>
              <tr v-for="row in rows" :key="row.day">
                <td>{{ row.day }}</td><td>{{ row.ready ? '已核验' : row.expected ? '未通过' : '待采集' }} {{ row.samples?.join('、') }}</td>
                <td v-for="(value,i) in [row.expected,row.received,row.suspended,row.missing,row.conflicts,row.st,row.star,row.growth]" :key="i">{{ value ?? '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <Pagination :pager="pager" label="逐日核验"/>
      </details>
      <p>未复权行情。图表遇到缺口会截断，主板筛选需要连续 10 个交易日。</p>
      </section>
      <div v-if="!maintenance">
        <form class="lookup-bar actions" novalidate @submit.prevent="submitQuery">
          <label class="symbol"><Search :size="16"/>
            <input ref="queryInput" v-model.trim="code" placeholder="六位股票代码" aria-label="股票代码" inputmode="numeric" maxlength="6" @focus="queryInput?.select()"/>
          </label>
          <label class="date"><CalendarDays :size="16"/><DateField v-model="day" aria-label="截止日" required :min="info.first" :max="last"/></label>
          <label class="basis"><input type="number" min="0" step="any" aria-label="持仓成本（元）" v-model.number="basis" placeholder="成本（选填）"/><span>元</span></label>
          <button class="primary">查询日线</button>
        </form>
        <p role="alert" v-if="validation" class="feedback">{{ validation }}</p>
        <div class="context">
          <div v-if="picked.length" class="browse">
            <button :aria-label="official?.daily?'上一只推荐股':'上一只入选股'" :disabled="picked.length<2" @click="choose(-1)"><ChevronLeft :size="16"/></button>
            <button @click="choose(0)">{{ index>=0?listName+' '+(index+1)+' / '+picked.length:'浏览'+listName }}</button>
            <button :aria-label="official?.daily?'下一只推荐股':'下一只入选股'" :disabled="picked.length<2" @click="choose(1)"><ChevronRight :size="16"/></button>
          </div>
          <span v-if="origin==='上次查看'">上次查看</span>
          <span class="cutoff">已核验至 {{ last }}</span>
          <button v-if="day!==last" @click="day=last;query()">回到最新</button>
          <a v-if="info.pending" :href="tabLink('data')">待补 {{ info.pending }} 日</a>
          <a href="#screener?strategy=breakout">盘中观察</a>
        </div>
        <QuoteView v-if="active" :tab="tab" :key="active.code+active.day" v-bind="active" :live="active.day===last" @verified="refresh"/>
        <section v-else class="start">
          <Search :size="22"/>
          <h2>输入股票代码查看{{ tabs[tab] }}</h2>
          <p>可查询 {{ info.first }} 至 {{ last }} 的行情，填写成本后可查看浮动盈亏。</p>
          <a href="#screener">去策略选股</a>
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.quotes-desk,.quotes-desk > div { min-width:0 }
.heading,.dates,.actions,.context,.browse,label { display:flex; align-items:center; flex-wrap:wrap }
.heading,.dates { gap:10px 24px }
.heading { justify-content:space-between }
.dates { background:var(--tint); padding:12px; color:var(--muted); border-radius:7px }
.dates b { margin-left:6px; color:var(--accent) }
.table-wrap { max-height:400px }
th { position:sticky; top:0; background:var(--panel) }
.maintenance p { margin:10px 0 }
.lookup-bar { display:grid; grid-template-columns:minmax(165px,260px) 162px 162px auto 1fr; gap:10px }
.lookup-bar label { color:var(--muted); font-size:14px; flex-wrap:nowrap; gap:8px; padding:0 12px; border:1px solid var(--border); border-radius:7px; background:var(--panel); min-width:0 }
.lookup-bar label:focus-within { border-color:var(--accent); box-shadow:0 0 0 3px var(--soft) }
.lookup-bar label :deep(input) { padding:0; width:100%; height:38px; min-width:0; color:var(--ink); outline:none }
.lookup-bar button { height:40px }
.context { gap:8px 18px; font-size:13px; color:var(--muted); min-height:49px; padding:8px 0 }
.context button { color:var(--accent) }
.browse { gap:4px }
.browse button { padding:4px; border-radius:5px; color:var(--nav) }
.browse button:hover { background:var(--soft); color:var(--accent) }
.cutoff { margin-left:auto }
.start { display:grid; justify-items:center; gap:10px; padding:54px 18px; color:var(--muted); text-align:center }
.start h2 { color:var(--ink) }
.feedback { color:var(--amber); margin-top:8px }
@media(max-width:1100px) {
  .lookup-bar { grid-template-columns:minmax(130px,1fr) 148px 142px auto auto; gap:6px }
  .lookup-bar button { padding-inline:10px }
}
@media(max-width:820px) {
  .lookup-bar { grid-template-columns:1fr 1fr auto }
  .symbol { grid-column:1/3 }
  .date,.basis { grid-row:2 }
  .lookup-bar .primary { grid-column:3; grid-row:1/3 }
  .lookup-bar label { padding:0 7px; gap:4px }
  .context { gap:4px 10px }
}
@media(max-width:520px) {
  .lookup-bar { grid-template-columns:1fr 1fr }
  .symbol { grid-column:1 }
  .date,.basis { grid-row:auto }
  .lookup-bar .primary { grid-row:2; grid-column:2 }
  .basis { grid-column:1 }
  .cutoff { margin-left:0 }
}
</style>
