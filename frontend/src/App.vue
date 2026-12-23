<script setup lang="ts">
import SelectField from '@/SelectField.vue'
/** 本机工作台。页面导航独立于任务轮询，切换页面时不打断任务。 */
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  ArrowLeft, ChevronRight, CircleAlert, SlidersHorizontal,
  ListChecks, Menu, Play, RefreshCw, Search, X
} from 'lucide-vue-next'
import { useIndustry } from '@/industry'
import IndustryFilter from '@/IndustryFilter.vue'
import IndustryEvidence from '@/IndustryEvidence.vue'
import Pagination from '@/Pagination.vue'
import SortLabel from '@/SortLabel.vue'
import { useSorting } from '@/sorting'
import { useIntraday } from '@/intraday'
import { usePagination } from '@/pagination'
import StrengthPreview from '@/StrengthPreview.vue'
import type { OfficialList } from '@/flow'
import OfficialRanking from '@/OfficialRanking.vue'
import FlowPick from '@/FlowPick.vue'
import { closeStrategies, intradayStrategies, selectedStrategy, type IntradayStrategy, type Strategy } from '@/strategy'
import { pattern } from '@/patterns'
import { logLink, logTarget } from '@/logLink'
import Sidebar from '@/Sidebar.vue'
import TrendLine from '@/TrendLine.vue'
import SelectionDetails from '@/SelectionDetails.vue'
import SelectionReason from '@/SelectionReason.vue'
import HintLayer from '@/HintLayer.vue'
import Notifications from '@/Notifications.vue'
import { currentPage, menuOf, pages, sections, toolTabs } from '@/navigation'
import { api, percent, tone, jobNames, type JobKind, type Selection, type Status } from '@/market'

// 日常选股先加载列表，图表和研究功能在进入对应页面时再加载。
const Discovery = defineAsyncComponent(() => import('@/Discovery.vue'))
const OutlookPanel = defineAsyncComponent(() => import('@/OutlookPanel.vue'))
const StageScreen = defineAsyncComponent(() => import('@/StageScreen.vue'))
const ActiveFlow = defineAsyncComponent(() => import('@/ActiveFlow.vue'))
const FlowHistory = defineAsyncComponent(() => import('@/FlowHistory.vue'))
const ModelPaper = defineAsyncComponent(() => import('@/ModelPaper.vue'))
const BurstStudy = defineAsyncComponent(() => import('@/BurstStudy.vue'))
const TodayScreen = defineAsyncComponent(() => import('@/TodayScreen.vue'))
const StudyDesk = defineAsyncComponent(() => import('@/StudyDesk.vue'))
const PaperDesk = defineAsyncComponent(() => import('@/PaperDesk.vue'))
const AfterClose = defineAsyncComponent(() => import('@/AfterClose.vue'))
const MarketEvents = defineAsyncComponent(() => import('@/MarketEvents.vue'))
const JobLog = defineAsyncComponent(() => import('@/JobLog.vue'))
const RecordList = defineAsyncComponent(() => import('@/RecordList.vue'))
const ConditionScan = defineAsyncComponent(() => import('@/ConditionScan.vue'))
const DailyHistory = defineAsyncComponent(() => import('@/DailyHistory.vue'))
const ResearchArchive = defineAsyncComponent(() => import('@/ResearchArchive.vue'))
const MarketChart = defineAsyncComponent(() => import('@/MarketChart.vue'))
const PlanTasks = defineAsyncComponent(() => import('@/PlanTasks.vue'))
const SystemSettings = defineAsyncComponent(() => import('@/SystemSettings.vue'))

const hash = ref(location.hash)
const page = ref(currentPage())
const toolsOpen = computed(() => toolTabs.some(item => item.page === page.value))
const viewTabs = computed(() => toolsOpen.value ? toolTabs : sections[menu.value])
const modelKey = computed(() => new URLSearchParams(hash.value.split('?')[1]).get('model') || undefined)
const usesRecords = computed(() => ['tools','records','events','logs','settings'].includes(page.value))
const menu=computed(()=>menuOf(page.value))
const strategy=ref<Strategy>(selectedStrategy(location.hash))
const intradayMode=computed(()=>Object.hasOwn(intradayStrategies,strategy.value) ? strategy.value as IntradayStrategy : undefined)
const closing=computed(()=>page.value==='tools' && strategy.value==='close')
function chooseStrategy(value:Strategy){
  strategy.value=value
  location.hash='tools?strategy='+value
}
const menuOpen = ref(false)
const dark = ref(localStorage.getItem('youzi-theme-v2') === 'dark')
const notifications = ref<InstanceType<typeof Notifications>>()

const logFilter=ref(logTarget(location.hash))
function navigate() {
  logFilter.value=logTarget(location.hash)
  hash.value = location.hash
  page.value = currentPage(hash.value)
  strategy.value = selectedStrategy(hash.value)
  menuOpen.value = false
  document.title = pages[page.value].title + ' · YouziQuant'
  window.scrollTo(0, 0)
}

function closeMenuOnDesktop() {
  if (window.innerWidth > 960) menuOpen.value = false
}

function onKey(event: KeyboardEvent) {
  if (event.key === 'Escape') menuOpen.value = false
}

watch(dark, value => {
  document.documentElement.dataset.theme = value ? 'dark' : 'light'
  localStorage.setItem('youzi-theme-v2', value ? 'dark' : 'light')
}, { immediate: true })

const status = ref<Status>({ jobs: [], latest: null })
const official = ref<OfficialList>()
const records = ref<Selection[]>([])
const selected = ref('')
const code = ref('')
const query = ref('')
const busy = ref(false)
const error = ref('')
const current = computed(() => records.value.find(r => r.id === selected.value) ?? records.value[0])
const detailsOpen = ref(false)
const previous = computed(() => records.value.find(r => r.date < current.value?.date))
const schedule = computed(() => status.value.schedule)
const latest = computed(() => status.value.latest)
const job = computed(() => status.value.jobs[0])
const running = computed(() => busy.value || status.value.jobs.some(item => item.state === 'running'))
const liveBatch = computed(() => closing.value && current.value?.id !== 'example' &&
  current.value?.id === records.value[0]?.id ? current.value?.id : undefined)
const { snapshot, failed:liveFailed, showToday, hideSurged, live, ticks, count:surgedCount,
  latestTime, refreshQuotes } = useIntraday(() => liveBatch.value)
const industry=useIndustry(()=>closing.value && current.value && current.value.id!=='example'
  ? current.value.date+' 15:00:00' : undefined, ()=>current.value?.picks ?? [])
const stocks = computed(() => industry.rankCandidates(current.value?.picks.filter(p =>
  (!live.value || !hideSurged.value || ticks.value[p.code]?.surged === false) &&
  industry.matches(p.code) && (p.name + p.code + p.sector).includes(query.value.trim())) ?? []))
const archiveSort = useSorting(() => stocks.value, {
  原序: p => p.rank, 股票: p => p.name, 收盘价: p => p.price, 信号日: p => p.r, '5日涨幅': p => p.r5
})
const quoteSort = useSorting(() => stocks.value, {
  原序: p => p.rank, 股票: p => p.name, 现价: p => ticks.value[p.code]?.price,
  今日涨跌: p => ticks.value[p.code]?.change, 最高涨幅: p => ticks.value[p.code]?.peak
})
const sorting = computed(() => live.value ? quoteSort : archiveSort)
const sort = computed(() => sorting.value.sort)
const sorted = computed(() => sorting.value.sorted.value)
const order = computed(() => sorting.value.order.value)
const { rows: visibleStocks, pager } = usePagination(() => sorted.value,
  [order, query, live, hideSurged, ()=>industry.recommended, ()=>industry.sector, ()=>industry.topic, ()=>industry.strong, () => current.value?.id])
const stock = computed(() => visibleStocks.value.find(p => p.code === code.value) ?? visibleStocks.value[0])
const sample = computed(() => current.value?.id === 'example')
const list = ref<HTMLElement>()
watch([() => pager.page, () => pager.size, order, query], () => {
  if (list.value) list.value.scrollTop = 0
})
const trends = ref<Record<string, number[]>>({})
const trendsFailed = ref(false)
const seed = ref<{ code:string, day:string, account?:number }>()
function simulate(symbol:string, day:string, account?:number) {
  seed.value = { code:symbol, day, account }
  location.hash = 'paper'
}
watch(page, value => { if (value!=='paper') seed.value = undefined })
const activeBatch = computed(() => closing.value ? current.value?.id : undefined)
const trendKey = computed(() => activeBatch.value && [activeBatch.value,current.value?.price_band?.join('-')].join(':'))

/** 整批加载缩略图，快速切换日期时丢弃上一个请求的响应。 */
watch(trendKey, async (_, __, cleanup) => {
  const batch = activeBatch.value
  let stale = false
  cleanup(() => { stale = true })
  trends.value = {}
  trendsFailed.value = false
  if (!batch) return
  try {
    const result = await api<Record<string, number[]>>('trends/' + batch)
    if (!stale) trends.value = result
  } catch {
    if (!stale) trendsFailed.value = true
  }
})
let timer: number

let pendingJob: number | undefined
let disposed = false

async function showRecord(id: string, symbol = '') {
  chooseStrategy('close')
  selected.value = id
  industry.reset()
  industry.recommended=!symbol
  if (symbol) hideSurged.value = false
  query.value = ''
  code.value = symbol
  const index = sorted.value.findIndex(row => row.code === symbol)
  pager.go(index < 0 ? 1 : Math.floor(index / pager.size) + 1)
  if (page.value !== 'tools') {
    page.value = 'tools'
  }
  await nextTick()
  if (list.value) {
    list.value.scrollTop = 0
    if (symbol) list.value.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: 'nearest' })
  }
}

async function refresh() {
  clearTimeout(timer)
  try {
    const fresh = await api<Status>('status')
    if (disposed) return
    status.value = fresh
    const tracked = fresh.jobs.find(item => item.id === pendingJob)
    if (usesRecords.value && (job.value?.state !== 'running' || !records.value.length)) {
      const history = await api<Selection[]>('records')
      if (disposed) return
      const newReport = history[0] && (records.value.length ? records.value[0].id !== history[0].id : !!pendingJob)
      records.value = history
      if (newReport && history[0].id !== 'example' && closing.value) {
        const values = await api<Record<string, number[]>>('trends/' + history[0].id).catch(() => undefined)
        if (values && !disposed) {
          const signals = Object.values(values).map(v => pattern(v)?.signal)
          const buys = signals.filter(v => v === '买点观察').length
          const sells = signals.filter(v => v === '卖点预警').length
          notifications.value?.show(history[0].date+' 盘后研判 · 买点观察 '+buys+' 只，卖点预警 '+sells+' 只', 'info')
        }
      }
    }
    if (tracked && tracked.state !== 'running') {
      pendingJob = undefined
      const success = tracked.state === 'success'
      notifications.value?.show(jobNames[tracked.kind] + ' · ' + tracked.message, success ? 'success' : 'error')
      if (success && tracked.kind === 'select' && records.value.length && closing.value) {
        await showRecord(records.value[0].id)
      }
    }
    error.value = ''
  } catch {
    error.value = '无法读取本地服务，请检查后端是否运行'
  } finally {
    clearTimeout(timer)
    if (!disposed) timer = window.setTimeout(refresh, error.value ? 4000 : running.value ? 1400 : 30000)
  }
}

// 只在需要旧策略记录的页面加载，不在日常选股和个人模拟盘推送其他模型的信号。
watch(usesRecords, needed => { if (needed) void refresh() })

async function submit(kind: JobKind) {
  if (running.value) return
  busy.value = true
  try {
    const result = await api<{ id: number }>('jobs/' + kind, true)
    pendingJob = result.id
    notifications.value?.show(jobNames[kind] + '已开始', 'info')
    await refresh()
  } catch (e) {
    notifications.value?.show(String(e), 'error')
    clearTimeout(timer)
    timer = window.setTimeout(refresh, 3000)
  } finally {
    busy.value = false
  }
}

function notify(message: string, failed: boolean) {
  notifications.value?.show(message, failed ? 'error' : 'success')
}

let reporting=false
function invalidField(event:Event){
  const field=event.target
  if(reporting || !(field instanceof HTMLInputElement || field instanceof HTMLSelectElement)) return
  reporting=true
  field.focus()
  const name=field.getAttribute('aria-label') || field.labels?.[0]?.firstChild?.textContent?.trim() || '输入项'
  const reason=field.validity.valueMissing ? '请填写必填内容' :
    field.validity.patternMismatch ? '格式不正确' :
    field.validity.stepMismatch ? '请检查数值步长或小数位数' :
    field.validity.rangeOverflow || field.validity.rangeUnderflow ? '超出允许范围' : '请检查输入内容'
  notify(name+' · '+reason,true)
  queueMicrotask(()=>{reporting=false})
}

function showLogs() {
  location.hash = 'logs'
}

onMounted(() => {
  window.addEventListener('hashchange', navigate)
  window.addEventListener('keydown', onKey)
  window.addEventListener('resize', closeMenuOnDesktop)
  navigate()
  refresh()
})
onUnmounted(() => {
  disposed = true
  window.removeEventListener('hashchange', navigate)
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('resize', closeMenuOnDesktop)
  clearTimeout(timer)
})
</script>

<template>
  <Sidebar :page="page" :running="running" :dark="dark" :open="menuOpen"
    @close="menuOpen=false" @theme="dark=!dark" />
  <Notifications ref="notifications"/>
  <HintLayer/>
  <main :inert="menuOpen" @invalid.capture.prevent="invalidField">
    <header>
      <button class="mobile-menu" aria-controls="sidebar" aria-label="打开菜单" @click="menuOpen=true"><Menu :size="22"/></button>
      <h1>{{ toolsOpen ? '研究工具' : pages[menu].title }}</h1>
      <a v-if="menu==='screener' && !toolsOpen" class="header-link" href="#tools">
        <SlidersHorizontal :size="16"/>研究工具
      </a>
      <a v-if="toolsOpen" class="header-link return-link" href="#screener"><ArrowLeft :size="16"/>返回选股</a>
      <SelectField v-if="page==='tools'" class="strategy-choice">
        <select aria-label="选择策略" :value="strategy"
          @change="chooseStrategy(($event.target as HTMLSelectElement).value as Strategy)">
          <option value="stages">分时选股</option>
          <optgroup label="今日盘中">
            <option v-for="(name,id) in intradayStrategies" :key="id" :value="id">{{ name }}</option>
          </optgroup>
          <optgroup label="收盘数据">
            <option v-for="(name,id) in closeStrategies" :key="id" :value="id">收盘 · {{ name }}</option>
          </optgroup>
        </select>
      </SelectField>
      <div v-if="closing" class="actions">
        <button :disabled="running" @click="submit('collect')"><RefreshCw :size="16"/>更新收盘数据</button>
        <button :disabled="running" class="primary" @click="submit('select')"><Play :size="16" fill="currentColor"/>回调筛选</button>
      </div>
    </header>
    <div class="content">
      <nav v-if="viewTabs" class="workspace-tabs" :aria-label="pages[menu].title+'视图'">
        <a v-for="item in viewTabs" :key="item.page" :href="'#'+item.page"
          :aria-current="page===item.page?'page':undefined">{{ item.title }}</a>
      </nav>
      <div v-if="error" class="notice warn" role="alert"><CircleAlert :size="16"/>{{ error }}</div>
      <a v-else-if="job?.state==='failed' && page!=='logs'" class="notice warn" href="#logs">
        <CircleAlert :size="16"/>{{ jobNames[job.kind] }}失败，查看运行日志
      </a>
      <div v-if="sample && (closing || page==='records')" class="notice warn">
        历史样例 · {{ current.date }}　仅有收盘曲线，首次选股将自动采集。
      </div>
      <OfficialRanking v-if="page!=='screener' && page!=='paper'" :key="page" :status="status" @ranking="official=$event"/>
      <FlowPick v-if="page==='screener'" :status="status" :running="running" @update="submit('increment')"/>
      <StrengthPreview v-if="page==='strength'" :status="status"/>
      <FlowHistory v-if="page==='picks'" :status="status"/>
      <StageScreen v-if="page==='tools' && strategy==='stages'" :status="status" :records="records"/>
      <ActiveFlow v-else-if="page==='tools' && strategy==='active'" :key="JSON.stringify(status.plan)+status.jobs.find(j=>j.kind==='increment' && j.state==='success')?.id"/>
      <BurstStudy v-else-if="page==='tools' && strategy==='burst'" :latest="status.latest?.date"/>
      <TodayScreen v-else-if="page==='tools' && intradayMode" :key="intradayMode" :strategy="intradayMode"
        :status="status" :running="running" @scan="submit('discovery')"/>
      <ConditionScan v-else-if="page==='tools' && strategy!=='close'" :key="strategy"
        :initial="strategy==='volume'?'放量上涨':'缩量回调'" :embedded="strategy!=='custom'"
        :plan="status.plan" :records="records" :selected="current?.id" @notify="notify"/>
      <template v-if="closing">
        <div v-if="current || latest" class="summary">
          <label v-if="current" class="date-picker">
            <SelectField>
              <select aria-label="选股日期" :value="current.id"
                @change="showRecord(($event.target as HTMLSelectElement).value)">
                <option v-for="r in records" :key="r.id" :value="r.id">{{ r.date }}</option>
              </select>
            </SelectField>
          </label>
          <template v-if="current">
            <div class="flow">
              <span>前 5 日涨停池 <b>{{ current.total }}</b></span>
              <ChevronRight :size="14"/>
              <span>核验通过 <b>{{ current.valid }}</b></span>
              <ChevronRight :size="14"/>
              <span v-if="current.price_band">{{ current.price_band.join('～') }} 元</span>
              <ChevronRight v-if="current.price_band" :size="14"/>
              <span>入选 <b>{{ current.picks.length }}</b></span>
            </div>
            <button class="why-button" :aria-expanded="detailsOpen" @click="detailsOpen=!detailsOpen">
              <ListChecks :size="16"/>{{ detailsOpen ? '收起明细' : '筛选明细' }}
              <span v-if="current.total>current.valid">{{ current.total-current.valid }} 只待核验</span>
            </button>
          </template>
          <time v-if="latest && (!current || current.id===latest.id)">收盘数据更新于 {{ latest.stamp }}</time>
          <time v-else-if="current?.stamp">选股归档于 {{ current.stamp }}</time>
        </div>
        <div v-if="current" class="watch-bar actions">
          <strong>{{ current.date }} 收盘信号</strong>
          <template v-if="snapshot?.state==='ready'">
            <div class="watch-modes">
              <button :aria-pressed="showToday" @click="showToday=true">今日对照</button>
              <button :aria-pressed="!showToday" @click="showToday=false">原始名单</button>
            </div>
            <label v-if="live"><input type="checkbox" v-model="hideSurged">隐藏已拉升（{{ surgedCount }}）及无报价（{{ current.picks.length-Object.keys(ticks).length }}）</label>
            <span v-if="live">今日最高涨幅 ≥ {{ snapshot.threshold }}% 标为已拉升</span>
            <button class="quote-time" @click="refreshQuotes"><RefreshCw :size="14"/>腾讯快照 {{ latestTime }}</button>
          </template>
          <span v-else-if="liveFailed || snapshot?.state==='unavailable'">今日报价未通过核验，仅显示收盘名单。</span>
          <span v-else-if="snapshot?.state==='gap'">收盘信号与今日之间可能缺少交易日，暂停盘中对照。</span>
          <span v-else>按收盘数据选股，盘中不重算排名。</span>
        </div>
        <IndustryFilter v-if="current && !sample" :model="industry"/>
        <SelectionDetails v-if="current && detailsOpen" :record="current" :previous="previous"
          @close="detailsOpen=false" @pick="detailsOpen=false; showRecord(current.id, $event)" />
        <div v-if="latest && !latest.published" class="notice">
          {{ latest.date }} 行情已更新，点击“收盘选股”生成名单。
        </div>
        <section class="empty" v-if="!current">暂无选股记录，点击“收盘选股”获取行情并筛选。</section>
        <div v-else class="workspace">
          <section class="candidates">
            <div class="section-title">
              <h2>{{ live ? '今日观察' : '收盘候选' }} <em>{{ stocks.length }}</em></h2>
              <label class="search">
                <Search :size="15"/>
                <input v-model="query" aria-label="搜索股票" placeholder="名称、代码或行业">
                <button v-if="query" aria-label="清空搜索" @click="query=''"><X :size="14"/></button>
              </label>
            </div>
            <div class="line labels">
              <span><SortLabel :sort="sort" label="原序"/></span><span><SortLabel :sort="sort" label="股票"/></span>
              <span class="trend-label" data-hint="近 20 根有效日线，红涨绿跌，各股独立缩放">20日走势</span>
              <span v-for="label in sort.labels.slice(2)" :key="label"><SortLabel :sort="sort" :label="label"/></span>
            </div>
            <p v-if="trendsFailed" class="trend-error">走势加载失败，请刷新重试。</p>
            <div ref="list" class="scroll">
              <button v-for="p in visibleStocks" :key="p.code" class="line" :aria-pressed="p.code===stock.code" @click="code=p.code">
                <b>{{ p.rank }}</b>
                <span><strong>{{ p.name }}</strong><small>{{ p.code }}</small></span>
                <TrendLine :prices="trends[p.code]"/>
                <template v-if="live">
                  <span>{{ ticks[p.code]?.price.toFixed(2) ?? '—' }}</span>
                  <span :class="tone(ticks[p.code]?.change ?? null)">{{ percent(ticks[p.code]?.change ?? null) }}</span>
                  <span :class="{'surged':ticks[p.code]?.surged}">{{ percent(ticks[p.code]?.peak ?? null) }}
                    <small v-if="ticks[p.code]?.surged">已拉升</small></span>
                </template>
                <template v-else>
                  <span>{{ p.price.toFixed(2) }}</span>
                  <span :class="tone(p.r)">{{ percent(p.r) }}</span>
                  <span :class="tone(p.r5)">{{ percent(p.r5) }}</span>
                </template>
              </button>
              <p class="empty" v-if="!stocks.length">{{ query || industry.active ? '入选名单没有匹配项' : live && hideSurged ? '均已拉升或无有效报价，可取消隐藏查看' : '本期没有符合条件的股票' }}
                <button class="lookup" @click="detailsOpen=true">查看筛选明细</button>
              </p>
            </div>
            <Pagination :pager="pager" label="入选股票"/>
          </section>
          <section class="detail" v-if="stock">
            <div class="quote">
              <div><h2>{{ stock.name }}</h2><span>{{ stock.code }}</span><em>{{ stock.sector }}</em></div>
              <div :class="tone(stock.r)"><small>{{ current.date }} 收盘 </small><b>{{ stock.price.toFixed(2) }}</b>{{ percent(stock.r) }}</div>
            </div>
            <div v-if="live" class="tick-detail">
              <template v-if="ticks[stock.code]">
                <span>今日 {{ ticks[stock.code].time }}</span>
                <b :class="tone(ticks[stock.code].change)">{{ ticks[stock.code].price.toFixed(2) }}　{{ percent(ticks[stock.code].change) }}</b>
                <span>最高涨幅 {{ percent(ticks[stock.code].peak) }}</span>
                <strong v-if="ticks[stock.code].surged" class="surged">已拉升</strong>
              </template>
              <span v-else>无有效报价，无法判断今日走势</span>
            </div>
            <div class="stock-tools">
              <a href="#review">盘后研判</a>
              <a href="#study?model">最新模型验证</a>
              <a v-if="!sample" :href="'#quotes?code='+stock.code+'&day='+current.date">按信号日查看</a>
            </div>
            <IndustryEvidence :model="industry" :code="stock.code"/>
            <SelectionReason :plan="status.plan" :stock="stock" :count="current.picks.length"/>
            <MarketChart :live="!sample && current.id===latest?.id" :batch="current.id" :code="stock.code" />
            <OutlookPanel v-if="!sample" :day="current.date" :code="stock.code"/>
          </section>
          <section v-else class="empty">请选择候选股查看行情</section>
        </div>
        <footer>原排名和走势图截至 {{ current?.date }} 收盘。盘中对照每 30 秒刷新一次，报价可能延迟，不参与回测和自动买入。公开版 R 只筛选近期涨停的沪深主板股票，排除 ST、退市标记、科创板和创业板。排名按历史涨幅计算，不代表上涨概率。</footer>
      </template>
      <Discovery v-if="page==='discovery'" :status="status" :running="running" @scan="submit('discovery')"/>
      <ModelPaper v-if="page==='models'" :preferred="modelKey" :status="status"/>
      <StudyDesk v-if="page==='study'" :key="hash" :status="status" :running="running" @train="submit('train')"/>
      <PaperDesk v-if="page==='paper'" :status="status" :running="running" :seed="seed"
        @update="submit('increment')" @notify="notify"/>
      <AfterClose v-if="page==='review'" :official="official" @simulate="simulate"/>
      <MarketEvents v-if="page==='events'" :official="official"/>
      <ResearchArchive v-if="page==='signals'"/>
      <DailyHistory v-if="page==='quotes'" :hash="hash" :official="official" :running="running" @update="submit('increment')"/>
      <RecordList v-if="page==='records'" :records="records" @select="showRecord"/>
      <PlanTasks v-if="(page==='tasks' || page==='researchTasks') && schedule" :key="page"
        :research="page==='researchTasks'" :status="status" :running="running"
        @saved="status.schedule=$event; refresh()" @refresh="refresh" @notify="notify"/>
      <SystemSettings v-if="page==='settings'" :hash="hash" :plan="status.plan" @plan-saved="status.plan=$event; refresh()" :running="running"
        :has-report="!!records.length && !sample" :job="job" @submit="submit"
        @logs="showLogs" @notify="notify" />
      <template v-if="page==='logs'">
        <div v-if="logFilter" class="actions log-scope">
          <h2>{{ logFilter.label }} · 执行日志</h2>
          <div v-if="logFilter.account" class="periods account-logs" aria-label="切换账户日志">
            <a :href="logLink('auto_intraday', logFilter.account)" :aria-current="logFilter.kind==='auto_intraday'?'page':undefined">盘中买入</a>
            <a :href="logLink('auto_buy', logFilter.account)" :aria-current="logFilter.kind==='auto_buy'?'page':undefined">收盘买入</a>
          </div>
          <a href="#logs">查看全部日志</a>
        </div>
        <JobLog :key="logFilter?.label ?? 'all'" :status="status" :record="logFilter?undefined:records[0]"
          :fixed-kind="logFilter?.kind" :account="logFilter?.account"/>
      </template>
    </div>
  </main>
</template>
