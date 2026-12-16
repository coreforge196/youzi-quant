<script setup lang="ts">
/** 管理当前信号、历史批次和采集任务，按批次切换量价详情。 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  Activity, ChartNoAxesCombined, CheckCircle2, CircleAlert, Database, Download,
  History, LayoutDashboard, ListFilter, Monitor, ScanLine, Search, X
} from 'lucide-vue-next'
import DailyHistory from '@/DailyHistory.vue'
import ResearchArchive from '@/ResearchArchive.vue'
import MarketChart from '@/MarketChart.vue'
import { api, percent, tone, type JobKind, type Selection, type Status } from '@/market'

const tabs = [
  { name: '选股工作台', icon: LayoutDashboard },
  { name: '选股历史', icon: History },
  { name: '采集日志', icon: Database }
]
const tab = ref(0)
const historyTab = ref('每日归档')
const status = ref<Status>({ jobs: [], latest: null })
const records = ref<Selection[]>([])
const selected = ref('')
const code = ref('')
const query = ref('')
const busy = ref(false)
const error = ref('')
const current = computed(() => records.value.find(r => r.id === selected.value) ?? records.value[0])
const latest = computed(() => status.value.latest)
const job = computed(() => status.value.jobs[0])
const running = computed(() => busy.value || job.value?.state === 'running')
const stocks = computed(() => current.value?.picks.filter(p =>
  (p.name + p.code + p.sector).includes(query.value.trim())) ?? [])
const stock = computed(() => stocks.value.find(p => p.code === code.value) ?? stocks.value[0])
const sample = computed(() => current.value?.id === 'example')
const list = ref<HTMLElement>()
let timer: number

function showRecord(id: string, symbol = '') {
  selected.value = id
  query.value = ''
  code.value = symbol
  tab.value = 0
  if (list.value) list.value.scrollTop = 0
}

async function refresh(reset = false) {
  clearTimeout(timer)
  try {
    status.value = await api<Status>('status')
    if (job.value?.state !== 'running' || !records.value.length) {
      const history = await api<Selection[]>('records')
      if (!selected.value || selected.value === records.value[0]?.id) selected.value = ''
      records.value = history
      if (reset && job.value?.state === 'success' && job.value.kind === 'select') {
        showRecord(records.value[0].id)
      }
    }
    error.value = ''
    const pending = job.value?.state === 'running'
    timer = window.setTimeout(() => refresh(reset && pending), pending ? 1400 : 30000)
  } catch {
    error.value = '无法读取本地服务，请检查启动窗口'
    timer = window.setTimeout(() => refresh(reset), 4000)
  }
}

async function submit(kind: JobKind) {
  busy.value = true
  try {
    await api('jobs/' + kind, true)
    await refresh(true)
  } catch (e) {
    error.value = String(e)
    timer = window.setTimeout(() => refresh(), 3000)
  } finally {
    busy.value = false
  }
}

onMounted(() => refresh())
onUnmounted(() => clearTimeout(timer))
</script>

<template>
  <header>
    <div class="wrap head">
      <div class="brand"><i><ChartNoAxesCombined :size="24" /></i>YouziQuant</div>
      <nav>
        <button v-for="(item,i) in tabs" :key="item.name" :aria-pressed="tab===i" @click="tab=i">
          <component :is="item.icon" :size="17"/>{{ item.name }}
        </button>
      </nav>
      <span class="local" title="服务运行期间每日检查，错过后启动补查"><Monitor :size="16"/>18:30 自动选股</span>
    </div>
  </header>
  <main class="wrap">
    <div class="heading">
      <div>
        <h1>{{ tab === 0 ? '强势股回调' : tabs[tab].name }}
          <span v-if="tab===0">R 规则</span>
        </h1>
        <div class="meta" v-if="latest">
          <span><i class="dot"></i>行情截至 {{ latest.date }} 收盘</span>
          <span>核验 {{ latest.valid }} / {{ latest.total }} 只</span>
          <button v-if="latest.total > latest.valid" @click="tab=2">
            <CircleAlert :size="14"/>{{ latest.total - latest.valid }} 只待核验
          </button>
          <span>更新于 {{ latest.stamp }}</span>
        </div>
        <div v-else class="meta">沪深主板 · 暂无本地采集记录</div>
      </div>
      <div class="actions">
        <button :disabled="running" @click="submit('collect')"><Download :size="17"/>采集行情</button>
        <button :disabled="running" class="primary" @click="submit('select')"><ScanLine :size="18"/>一键选股</button>
      </div>
    </div>
    <div class="notice" role="status" v-if="error || running || job?.state==='failed'">
      <Activity :size="17"/>{{ error || job?.message || '准备中' }}
    </div>
    <div v-else-if="latest && !latest.published" class="notice">
      {{ latest.date }} 行情已入库，点击“一键选股”生成本批名单。下方保留原记录。
    </div>
    <div v-if="sample && tab!==2" class="notice">
      历史样例 · {{ current.date }}　仅保留收盘曲线，无成交量。首次选股将自动采集。
    </div>

    <section class="empty" v-if="tab===0 && !current">暂无名单，首次选股将自动采集行情。</section>
    <div v-if="tab===0 && current" class="workspace">
      <section class="candidates">
        <div class="section-title">
          <h2>候选股票 <em>{{ stocks.length }}</em></h2>
          <select v-if="!sample" aria-label="切换信号日期" :value="current.id"
            @change="showRecord(($event.target as HTMLSelectElement).value)">
            <option v-for="r in records" :key="r.id" :value="r.id">{{ r.date }}</option>
          </select>
          <span v-else>{{ current.date }}</span>
        </div>
        <label class="search">
          <Search :size="16"/>
          <input v-model="query" aria-label="搜索股票" placeholder="搜索名称、代码或行业">
          <button v-if="query" aria-label="清空搜索" @click="query=''"><X :size="16"/></button>
        </label>
        <div ref="list" class="scroll">
          <div class="line labels"><span>排名</span><span>股票</span><span>收盘价</span><span>当日涨跌</span><span>5日涨幅</span></div>
          <button v-for="p in stocks" :key="p.code" class="line" :aria-pressed="p.code===stock.code" @click="code=p.code">
            <b>{{ p.rank }}</b>
            <span><strong>{{ p.name }}</strong><small>{{ p.code }}</small></span>
            <span>{{ p.price.toFixed(2) }}</span>
            <span :class="tone(p.r)">{{ percent(p.r) }}</span>
            <span :class="tone(p.r5)">{{ percent(p.r5) }}</span>
          </button>
          <p class="empty" v-if="!stocks.length">{{ query ? '没有匹配的股票' : '本期无股票符合 R 规则' }}</p>
        </div>
      </section>
      <section class="detail" v-if="stock">
        <div class="quote">
          <div><h2>{{ stock.name }}</h2><span>{{ stock.code }}</span><em>{{ stock.sector }}</em></div>
          <div :class="tone(stock.r)"><b>{{ stock.price.toFixed(2) }}</b>{{ percent(stock.r) }}</div>
        </div>
        <MarketChart :batch="current.id" :code="stock.code" />
        <div class="reasons">
          <h2><ListFilter :size="18"/>入选理由</h2>
          <div class="facts">
            <div><small>此前 5 日涨停</small><b>{{ stock.count }} 次</b><small>至少 1 次</small></div>
            <div><small>此前 5 日涨幅</small><b class="up">{{ percent(stock.prev) }}</b><small>不低于 8%</small></div>
            <div><small>当日涨跌</small><b class="down">{{ percent(stock.r) }}</b><small>回落 1% 至 5%</small></div>
            <div><small>5 日日均成交额</small><b>{{ stock.avg.toFixed(2) }} 亿</b><small>不低于 1 亿</small></div>
          </div>
          <p><CheckCircle2 :size="15"/>核验涨停日　{{ stock.dates }}</p>
        </div>
      </section>
      <section v-else class="empty">暂无可展示的个股</section>
    </div>

    <div v-if="tab===1" class="actions history-tabs">
      <button v-for="name in ['每日归档','历史复算','历史日线']" :key="name"
        :class="{primary:historyTab===name}" @click="historyTab=name">{{ name }}</button>
    </div>
    <ResearchArchive v-if="tab===1 && historyTab==='历史复算'" />
    <DailyHistory v-if="tab===1 && historyTab==='历史日线'" />
    <section v-if="tab===1 && historyTab==='每日归档'" class="panel">
      <h2>历史名单与后续涨跌 <em v-if="!sample">{{ records.length }} 个信号日</em></h2>
      <p v-if="!records.length">暂无归档</p>
      <p v-else-if="!sample">从 {{ records.at(-1)?.date }} 起按信号日归档。同日重复选股只展示最近一次结果。</p>
      <p>从信号收盘后按市场交易日复合计算，缺失或尚未到期显示 —。仅观察价格变化，不代表成交收益。</p>
      <details v-for="(r,i) in records" :key="r.id" :open="i===0">
        <summary>{{ r.date }}　{{ r.picks.length }} 只　{{ r.stamp || '历史样例' }}</summary>
        <div class="table-wrap"><table>
          <thead><tr><th>排名</th><th>股票</th><th>信号收盘</th><th>次日</th><th>3 日</th><th>5 日</th><th>详情</th></tr></thead>
          <tbody><tr v-for="p in r.picks" :key="p.code">
            <td>{{ p.rank }}</td><td>{{ p.name }}　{{ p.code }}</td><td>{{ p.price.toFixed(2) }}</td>
            <td v-for="(v,j) in p.moves ?? [null,null,null]" :key="j" :class="tone(v)">{{ percent(v) }}</td>
            <td><button @click="showRecord(r.id,p.code)">查看行情</button></td>
          </tr></tbody>
        </table></div>
      </details>
    </section>
    <section v-if="tab===2" class="panel">
      <h2>自动更新</h2>
      <p>本地服务运行时，每个工作日北京时间 18:30 采集、选股并归档。失败后每小时重试，启动时补查最近一期。休市或缺少新行情时保留原名单。</p>
      <h2>数据核验</h2>
      <p>东方财富涨停池 · 搜狐未复权日线 · 腾讯交易日与简称核对。北京时间 18:00 后纳入当天收盘。</p>
      <p v-if="latest">池内核验率 {{ (100*latest.valid/latest.total).toFixed(1) }}%
        <span v-for="(n,reason) in latest.issues" :key="reason">　{{ reason }} {{ n }} 只</span>
      </p>
      <details v-if="current?.missing?.length"><summary>{{ current.date }} 名单待核验明细</summary>
        <p v-for="row in current.missing" :key="row[0]">{{ row.join('　') }}</p>
      </details>
      <h2>最近操作</h2>
      <p v-if="!status.jobs.length">尚未执行任务</p>
      <div v-for="j in status.jobs" :key="j.id" class="job">
        <span>{{ j.started }}</span><strong>{{ {daily:'自动选股',select:'一键选股',collect:'采集行情'}[j.kind] }}</strong>
        <b :class="{up:j.state==='failed',down:j.state==='success'}">{{ {running:'执行中',success:'完成',failed:'失败'}[j.state] }}</b>
        {{ j.message }}
      </div>
    </section>
    <footer v-if="tab!==1 || historyTab==='每日归档'">沪深主板 · 公开行情覆盖范围有限，按含信号日的 5 日涨幅排序。仅供研究，不接入证券账户。</footer>
  </main>
</template>
