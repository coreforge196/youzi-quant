<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
import PanelDialog from '@/PanelDialog.vue'
/** 使用所选日期的原始输入试算，结果和图表按同一数据源联动。 */
import { computed, onMounted, ref, watch } from 'vue'
import { Play, Save, Search, SlidersHorizontal } from 'lucide-vue-next'
import DateField from '@/DateField.vue'
import { useIndustry } from '@/industry'
import IndustryFilter from '@/IndustryFilter.vue'
import IndustryEvidence from '@/IndustryEvidence.vue'
import Pagination from '@/Pagination.vue'
import SortLabel from '@/SortLabel.vue'
import { useSorting } from '@/sorting'
import { usePagination } from '@/pagination'
import PriceCost from '@/PriceCost.vue'
import MarketChart from '@/MarketChart.vue'
import { api, percent, tone, type PricePlan, type Selection } from '@/market'
import { compare, explainFailure, ratioText, templates, type Filters, type Group, type Result } from '@/filters'

/** 日常批次取自正式记录，历史主板的日期另选。 */
const props = defineProps<{ initial?:string, embedded?:boolean, plan?: PricePlan | null, records: Selection[], selected?: string }>()
const emit = defineEmits<{ notify: [message: string, failed: boolean] }>()
const records = computed(() => props.records.filter(row => row.id !== 'example'))
const history = ref(false)
const batch = ref('')
const day = ref('')
const coverage = ref<{ full: boolean, first?: string, last?: string }>()
const template = ref(props.initial ?? '缩量回调')
const rule = ref<Filters>({ ...templates[template.value] })
const result = ref<Result>()
const error = ref('')
const loading = ref(false)
const search = ref('')
const reason = ref('')
const group = ref<Group>('本次入选')
const chosen = ref('')
const key = 'youzi-scan-presets-v1'
const saved = ref<{ name: string, rule: Filters }[]>([])
const saveOpen = ref(false)
const saveError = ref('')
const name = ref('')
const root = ref<HTMLElement>()
let request = 0

const groups = computed(() => compare(result.value?.rows ?? []))
const causes = computed(() => {
  const counts = new Map<string, number>()
  for (const item of result.value?.rows ?? []) {
    if (item.reason) counts.set(item.reason, (counts.get(item.reason) ?? 0) + 1)
  }
  return [...counts].sort((a,b) => b[1] - a[1])
})
const industry=useIndustry(()=>result.value ? result.value.date+' 15:00:00' : undefined, ()=>groups.value[group.value])
const matches = computed(() => {
  const items=groups.value[group.value].filter(row =>
  industry.matches(row.code) && (!reason.value || row.reason === reason.value) && (row.code + row.name).includes(search.value.trim()))
  return group.value==='本次入选' ? industry.rankCandidates(items) : items
})
const { sorted, order, sort } = useSorting(() => matches.value, {
  原序: r => r.rank, 股票: r => r.name, 当日涨跌: r => r.r, 量能倍数: r => r.ratio, '5日涨幅': r => r.r5
})
const { rows, pager } = usePagination(() => sorted.value, [order, group, reason, search, result, ()=>industry.recommended, ()=>industry.sector, ()=>industry.topic, ()=>industry.strong])
const stock = computed(() => rows.value.find(row => row.code === chosen.value) ?? rows.value[0])
const source = computed(() => history.value ? day.value : batch.value)
const params = computed(() => ({
  ...(history.value ? { day: day.value } : { batch: batch.value }),
  filters: { ...rule.value, limit_up: !history.value || rule.value.limit_up }
}))

function selectGroup(value: Group) {
  group.value = value
  reason.value = ''
  search.value = ''
}

function preset(value: string) {
  template.value = value
  const selected = saved.value.find(item => item.name === value)
  rule.value = { ...(selected?.rule ?? templates[value]) }
  if (source.value) run()
}

function save() {
  const title = name.value.trim()
  if (!title || Object.hasOwn(templates, title) || saved.value.some(item => item.name === title)) {
    saveError.value = '请换一个未使用的方案名称'
    return
  }
  const next = [...saved.value, { name: title, rule: { ...params.value.filters } }]
  try {
    localStorage.setItem(key, JSON.stringify(next))
    saved.value = next
    template.value = title
    name.value = ''
    saveOpen.value = false
    emit('notify', '方案已保存在当前浏览器', false)
  } catch {
    saveError.value = '浏览器存储不可用，方案未保存'
  }
}

async function run() {
  if (!source.value) return
  if (rule.value.minimum > rule.value.maximum) {
    error.value = '当日涨跌幅下限不能高于上限'
    return
  }
  const id = ++request
  error.value = ''
  loading.value = true
  result.value = undefined
  selectGroup('本次入选')
  try {
    const data = await api<Result>('scan', { post: params.value })
    if (request === id) result.value = data
  } catch (e) {
    if (request === id) error.value = String(e)
  } finally {
    if (request === id) loading.value = false
  }
}

watch(params, () => {
  request++
  result.value = undefined
  loading.value = false
  error.value = ''
}, { flush: 'sync' })

watch([order, group, reason, search, result, () => pager.page, () => pager.size], () => {
  chosen.value = ''
  if (root.value) root.value.scrollTop = 0
})
watch(records, list => {
  if (!list.length || list.some(row => row.id === batch.value)) return
  batch.value = list.find(row => row.id === props.selected)?.id ?? list[0].id
  if (!history.value) run()
}, { immediate: true })

onMounted(async () => {
  try {
    const entries = JSON.parse(localStorage.getItem(key) ?? '[]')
    if (Array.isArray(entries)) saved.value = entries.filter(item => item?.name && item?.rule)
  } catch {
    emit('notify', '无法读取已保存的方案', true)
  }
  try {
    coverage.value = await api('coverage')
    if (coverage.value?.last && !history.value) day.value = coverage.value.last
  } catch {
    emit('notify', '未能读取历史日线库范围', true)
  }
})
</script>

<template>
  <p v-if="initial" class="notice">基于已收盘数据试算，切换策略不覆盖正式归档。今日盘中请使用上方“盘中”策略。</p>
  <section class="criteria">
    <form @submit.prevent="run">
      <div class="controls">
        <SelectField>
          <select aria-label="股票池" v-model="history" @change="run">
            <option :value="false">近期涨停池</option>
            <option :value="true" :disabled="!coverage?.full">历史沪深主板</option>
          </select>
        </SelectField>
        <DateField v-if="history" aria-label="历史交易日" v-model="day" required
          :min="coverage?.first" :max="coverage?.last"/>
        <SelectField v-else>
          <select v-model="batch" aria-label="归档日期" @change="run">
            <option v-if="!records.length" value="">暂无正式归档</option>
            <option v-for="record in records" :key="record.id" :value="record.id">{{ record.date }}</option>
          </select>
        </SelectField>
        <div v-if="!embedded" class="switch">
          <button type="button" v-for="(_, title) in templates" :key="title"
            :aria-pressed="template === title" @click="preset(title)">{{ title }}</button>
        </div>
        <SelectField v-if="saved.length && !embedded">
          <select aria-label="我的方案" :value="Object.hasOwn(templates,template) ? '' : template"
            @change="preset(($event.target as HTMLSelectElement).value)">
            <option value="" disabled>{{ template ? '我的方案' : '自定义条件' }}</option>
            <option v-for="item in saved" :key="item.name">{{ item.name }}</option>
          </select>
        </SelectField>
        <div class="actions">
          <button type="button" aria-haspopup="dialog" :disabled="!result" @click="saveError=''; saveOpen=true">
            <Save :size="15"/>另存方案
          </button>
          <button class="primary" :disabled="!source || loading"><Play :size="15"/>运行筛选</button>
        </div>
      </div>
      <p v-if="history">可筛选至 {{ coverage?.last }}。仅沪深主板，排除科创板、创业板和近 10 日有 ST 标记的股票。简称仅供识别。</p>
      <p v-else>仅沪深主板近 5 日涨停股，排除 ST、退市标记、科创板和创业板。<template v-if="coverage?.full">切换到历史沪深主板可查至 {{ coverage.last }}。</template>
        <a v-else-if="coverage" href="#settings?tab=data">下载历史日线库</a>
      </p>
      <p v-if="plan" class="plan">收盘价 <b>{{ plan.min_fen/100 }}～{{ plan.max_fen/100 }} 元</b>，含上下限。<a href="#settings">修改范围</a></p>
      <div class="fields" @input="template=''">
        <label>当日涨跌幅（%）
          <span><input aria-label="涨跌下限" type="number" step="0.01" min="-11" max="11" required v-model.number="rule.minimum">
            至 <input aria-label="涨跌上限" type="number" step="0.01" min="-11" max="11" required v-model.number="rule.maximum"></span>
        </label>
        <label>此前 5 日涨幅 ≥（%）
          <input type="number" step="0.01" min="-100" max="100" required v-model.number="rule.previous">
        </label>
        <label>5 日均额 ≥（亿元）
          <input type="number" step="0.01" min="0" max="1000" required v-model.number="rule.turnover">
        </label>
        <label>当日量 / 此前 5 日均量
          <span><SelectField>
                  <select aria-label="量能条件" v-model="rule.volume">
              <option value="any">不限</option><option value="below">低于</option><option value="at_least">至少</option>
            </select>
                </SelectField>
          <template v-if="rule.volume!=='any'">
            <input aria-label="成交量倍数" type="number" step="0.01" min="0.01" max="100" required v-model.number="rule.multiple">倍
          </template></span>
        </label>
        <label v-if="history">此前 5 日涨停
          <SelectField>
            <select aria-label="涨停条件" v-model="rule.limit_up"><option :value="true">至少一次</option><option :value="false">不限</option></select>
          </SelectField>
        </label>
      </div>
    </form>
    <PanelDialog v-if="saveOpen && result" title="另存筛选方案" :width="420" @close="saveOpen=false">
      <form class="save" @submit.prevent="save" novalidate>
        <label>方案名称
          <input placeholder="输入名称，最多 20 字" autofocus aria-label="方案名称" maxlength="20" v-model="name"
            @input="saveError=''" required>
        </label>
        <p v-if="saveError" role="alert" class="save-error">{{ saveError }}</p>
        <div class="actions">
          <button type="button" @click="saveOpen=false">取消</button>
          <button class="primary">保存到此浏览器</button>
        </div>
      </form>
    </PanelDialog>
  </section>

  <div v-if="error" role="alert" class="notice warn">{{ error }}</div>
  <section v-else-if="!result" class="empty">
    {{ loading ? '正在核对行情并比较两组条件…' : source ? '条件或日期已变化，点击“运行筛选”查看新结果。' : '请先在策略选股生成正式归档，或选择历史沪深主板。' }}
  </section>
  <template v-else>
    <div class="comparison">
      <button v-for="(rows, title) in groups" :key="title" :aria-pressed="group===title" @click="selectGroup(title)">
        {{ title==='仅原版' ? '仅强势回调' : title }} <b>{{ rows.length }}</b>
      </button>
      <span>同一天，用默认策略「强势回调」可选出 {{ groups.共同入选.length + groups.仅原版.length }} 只</span>
    </div>
    <IndustryFilter :model="industry" :allow-ranking="group==='本次入选'"/>
    <div class="workspace">
      <section class="candidates">
        <div class="section-title">
          <label class="search"><Search :size="15"/>
            <input placeholder="搜索池内股票" aria-label="搜索池内股票" v-model="search"
              @input="group='全部股票'; reason=''">
          </label>
          <SelectField>
            <select aria-label="排除原因" v-model="reason" @change="group='全部股票'; search=''">
              <option value="">全部原因</option>
              <option v-for="[cause,count] in causes" :key="cause" :value="cause">{{ cause }} · {{ count }}</option>
            </select>
          </SelectField>
        </div>
        <div class="scan-row labels"><span v-for="label in sort.labels" :key="label"><SortLabel :sort="sort" :label="label"/></span></div>
        <div class="scroll" ref="root">
          <button v-for="row in rows" :key="row.code" class="scan-row"
            :aria-pressed="stock?.code===row.code" @click="chosen=row.code">
            <span>{{ row.rank ?? '—' }}</span>
            <span><strong>{{ row.name }}</strong><small>{{ row.code }}</small></span>
            <template v-if="row.r!==undefined">
              <span :class="tone(row.r)">{{ percent(row.r) }}</span>
              <span>{{ ratioText(row.ratio, rule.multiple) }}</span>
              <span :class="tone(row.r5 ?? null)">{{ percent(row.r5 ?? null) }}</span>
            </template>
            <span v-else class="skip">{{ row.reason }}</span>
          </button>
          <p v-if="!matches.length" class="empty">{{ search ? '本期池内未找到这只股票' : '这组条件下没有股票' }}
            <button class="lookup" @click="selectGroup('全部股票')">查看全部股票和排除原因</button>
          </p>
        </div>
        <Pagination :pager="pager" label="条件选股"/>
      </section>
      <section v-if="stock" class="detail">
        <div class="quote">
          <div><h2>{{ stock.name }}</h2><span>{{ stock.code }}</span><em>{{ result.date }}</em></div>
          <div v-if="stock.price!==undefined" :class="tone(stock.r ?? null)">
            <b>{{ stock.price.toFixed(2) }}</b>{{ percent(stock.r ?? null) }}
          </div>
        </div>
        <IndustryEvidence :model="industry" :code="stock.code" :show-order="group==='本次入选'"/>
        <div v-if="stock.rank" class="stock-tools"><a :href="'#quotes?code='+stock.code+'&day='+result.date">查看个股行情</a></div>
        <div class="evidence">
          <h2><SlidersHorizontal :size="16"/>本次筛选 · {{ stock.rank ? '原策略第 '+stock.rank+' 名' : '未入选' }}</h2>
          <p v-if="stock.reason">{{ explainFailure(stock, result.filters) }}。</p>
          <template v-else>
            <p>当天涨跌幅 <b>{{ percent(stock.r ?? null) }}</b>，符合 {{ rule.minimum }}%～{{ rule.maximum }}% 的要求。
              <template v-if="rule.volume!=='any'">成交量为此前 5 日均量的 <b>{{ ratioText(stock.ratio,rule.multiple) }} 倍</b>，符合{{ rule.volume==='below'?'低于':'至少' }} {{ rule.multiple }} 倍的要求。</template>
            </p>
            <p>此前 5 日累计涨幅 <b>{{ percent(stock.prev ?? null) }}</b>，要求至少 {{ rule.previous }}%。近 5 日平均成交额 <b>{{ stock.avg?.toFixed(2) }} 亿元</b>，要求至少 {{ rule.turnover }} 亿元。<template v-if="result.filters.limit_up">此前 5 日有 {{ stock.count }} 次涨停。</template></p>
          </template>
          <p class="control-result"><b>默认策略「强势回调」</b> · {{ stock.base ? '入选' : '未入选' }}
            <template v-if="!stock.base">。{{ explainFailure(stock, result.filters, true) }}。</template>
          </p>
          <PriceCost v-if="plan && stock.price!==undefined" :plan="plan" :price="stock.price"/>
          <details>
            <summary>入选后怎么排名？</summary>
            <p>先看包括当天在内的 5 日涨幅，涨得多的排前面。涨幅相同时，当天成交额大的靠前。两项都一样时，股票代码小的靠前。</p>
            <p>点击表头只改变浏览顺序。落选时先显示第一条没达到的要求，其他条件也可能没通过。</p>
          </details>
        </div>
        <MarketChart v-if="stock.price!==undefined" :batch="result.batch ?? 'archive'" :code="stock.code"
          :live="!!result.batch && result.batch===records[0]?.id" :day="result.batch ? undefined : result.date"/>
      </section>
      <section class="empty" v-else>选择股票查看筛选依据和日线。</section>
    </div>
    <footer>试算不改变每日自动选股和归档。基础要求为{{ plan ? '收盘价符合个人范围' : '收盘至少 2 元' }}、近 10 日连续交易、至少 90 天历史。历史主板另排除近 10 日风险状态异常的股票。指标按原值比较，页面四舍五入。</footer>
  </template>
</template>

<style scoped>
.criteria { padding:16px 20px 18px; margin-bottom:16px }
.controls,.switch,.fields,.fields span,.comparison,.save { display:flex; align-items:center; gap:10px }
.controls,.fields,.comparison,.save { flex-wrap:wrap }
input:not(.search input),select { height:36px; padding:6px 9px; border-radius:7px; background:var(--panel);
  color:var(--ink); border:1px solid var(--border); font-size:14px; min-width:0; max-width:100% }
.controls .actions,.comparison > span { margin-left:auto }
.switch { background:var(--tint); padding:3px; border-radius:8px; gap:2px }
.switch button,.comparison button { padding:6px 12px; border-radius:6px; font-weight:600; color:var(--muted) }
button[aria-pressed=true],.switch button:hover,.comparison button:hover { background:var(--soft); color:var(--accent) }
.criteria p,.comparison > span,.evidence p,.fields label,small,.skip,.labels { font-size:13px; color:var(--muted) }
.criteria p { margin:10px 0 14px }
.fields { gap:10px 18px; align-items:flex-end }
.fields label { display:grid; gap:5px; min-width:0 }
.fields input { width:100%; max-width:150px }
.fields span input { width:82px }
.save label,.save label input,.save .actions { width:100% }
.save label input { display:block; padding:9px 11px; border:1px solid var(--border); border-radius:7px; margin-top:8px }
.save .actions { margin-top:10px; justify-content:flex-end }
.save .save-error { margin:0; color:var(--red) }
.comparison { margin-bottom:14px; gap:6px }
.comparison button { border:1px solid var(--border); background:var(--panel); font-size:13px }
.comparison button[aria-pressed=true] { background:var(--soft); border-color:var(--accent) }
.section-title select { max-width:46%; font-size:13px }
.scan-row { display:grid; grid-template-columns:28px minmax(74px,1.3fr) 1fr 1fr 1fr; align-items:center; gap:6px;
  padding:10px 15px; border-bottom:1px solid var(--grid); width:100%; text-align:right }
.scan-row > :first-child { text-align:center; white-space:nowrap }
.scan-row > :nth-child(2),.scan-row strong { display:block; text-align:left; overflow:hidden; white-space:nowrap; text-overflow:ellipsis }
.scan-row small { display:block; font-size:12px }
.skip { grid-column:3/-1 }
.labels,button.scan-row:hover:not([aria-pressed=true]),.evidence { background:var(--tint) }
.evidence { padding:14px 20px }
.evidence h2 { font-size:15px; color:var(--accent) }
.evidence p { margin-top:6px; line-height:1.8 }
.evidence b { color:var(--ink) }
.control-result { border-top:1px solid var(--border); padding-top:8px }
.evidence summary { padding:0; font-size:13px; color:var(--accent) }
@media(max-width:1200px) {
  .controls .actions,.comparison > span { margin-left:0 }
}
@media(max-width:650px) {
  .criteria { padding:12px }
  .fields { display:grid; grid-template-columns:1fr 1fr; gap:10px }
  .fields span { gap:4px }
  .fields span input { width:0; flex:1 }
  .fields input,.fields select { padding-inline:4px; max-width:100% }
  .switch { width:100%; justify-content:space-around }
  .switch button,.comparison button { padding:6px; font-size:12px }
  .fields label,.criteria p,.comparison > span { font-size:12px }
  .scan-row { padding-inline:8px; gap:3px; font-size:12px; grid-template-columns:27px minmax(64px,1.2fr) 1fr 1fr 1fr }
}
</style>
