<script setup lang="ts">
/** 按地址分别展示滚动涨停池、消息来源和用户主动生成的观察计划。 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { RefreshCw, Sparkles } from 'lucide-vue-next'
import { api } from '@/market'
import type { Study, StudyResponse } from '@/study'
import SelectField from '@/SelectField.vue'
import DataList from '@/DataList.vue'

interface Source { title:string, link:string, topics:string[] }
interface Article extends Source {
  channel:string
  source:string
  published:string
  first_seen:string
  excerpt?:string
  excerpt_seen?:string
  status:string
  evidence:string
  tone:string
  cue:string
  matches:Record<string,string>
  basis:string
}
interface News extends Article { others:Article[], latest:string, reports:number }
interface Channel {
  channel:string, source:string, checked?:string, success?:string, error?:string
  newest?:string, received?:number, stored:number
}
interface Calendar extends Source { date:string, end:string, status:string }
interface Feed {
  as_of:string
  rows:News[]
  enabled:boolean
  busy?:boolean
  checked?:string
  sources:Channel[]
  added?:number
  raw_count:number
  topics:Record<string,string[]>
  calendar:Calendar[]
  updated:string | null
  failures?:string[]
}
interface Sector { sector:string, hits:number, stocks:number, days:number }
interface Idea extends SourceTime { topic:string, title:string, link:string, rationale:string, confirm:string, avoid:string }
interface SourceTime { published?:string|null, first_seen?:string|null, event_day?:string|null }
const efforts = {low:'低', medium:'中', high:'高', xhigh:'超高', max:'最大'} as const
interface ModelInfo { model:string, reasoning_effort:keyof typeof efforts | null }
interface Brief extends ModelInfo { as_of:string, ideas:Idea[] }

function modelLabel(info:ModelInfo) {
  return info.reasoning_effort ? info.model+' · 推理强度 '+efforts[info.reasoning_effort] : info.model
}

import type { OfficialList } from '@/flow'
const rankingLabel = computed(()=>props.official?.daily ? '每日推荐' : '正式入选')
const props = defineProps<{official?:OfficialList}>()
const feed = ref<Feed>()
interface HeatReport {
  days: string[]
  rows: Sector[]
  latest: Sector[]
  updated: string | null
  source: 'intraday' | 'close' | 'archive'
  warning: string
}
const sectors = ref<HeatReport>()
const sectorBusy = ref(false)
const singleDay = ref(false)
const heatDay = computed(() => sectors.value?.days.at(-1))
const sectorRows = computed(() => singleDay.value ? sectors.value?.latest : sectors.value?.rows)
const aligned = computed(() => !!heatDay.value && props.official?.day === heatDay.value)
const sectorError = ref('')
const trouble = ref('')
const busy = ref(false)
const generating = ref(false)
const info = ref<ModelInfo & {configured:boolean}>()
const brief = ref<Brief>()
const aiError = ref('')
const topic = ref('')
const search = ref('')
const pages = [
  { key:'heat', label:'行业热度', href:'#events' },
  { key:'news', label:'新闻事件', href:'#events?tab=news' },
  { key:'ai', label:'AI 观察计划', href:'#events?tab=ai' }
] as const
const views = {
  clues:'题材线索', items:'消息明细', notices:'公司公告', calendar:'事件日历', sources:'采集来源'
} as const
type NewsView = keyof typeof views
const page = ref<typeof pages[number]['key']>('heat')
const view = ref<NewsView>('clues')
const showArticles = computed(() => view.value === 'items' || view.value === 'notices')
const scope = ref('')
const report = ref<Study>()
const result = ref('')
const today = computed(()=>feed.value?.as_of.slice(0,10))
const snapshot = computed(()=>report.value?.day===today.value ? report.value : undefined)
const warnings = (n:Article)=>['风险提示','多空并存'].includes(n.tone) || n.status==='传闻或澄清'
const short = (value?:string|null) => value ? value.slice(0,16).replace('T',' ') : '—'
const items = computed(()=>feed.value?.rows ?? [])
const byCompany = (n:Article)=>n.evidence==='公司披露'
const channels = computed(()=>feed.value?.sources ?? [])
const successes = computed(()=>channels.value.filter(c=>c.success&&!c.error).length)
const menu = computed(()=>Object.keys(feed.value?.topics ?? {}))
const clues = computed(()=>{
  const samples = Object.values(snapshot.value?.market.samples ?? {})
  return menu.value.map(name=>{
    const rows=items.value.filter(n=>n.topics.includes(name))
    const keys=feed.value!.topics[name]
    const sector=samples.filter(s=>keys.some(k=>s.sector.includes(k)))
    return {
      name, count:rows.length, current:rows.filter(n=>n.latest.slice(0,10)===today.value).length,
      risks:rows.filter(warnings).length, latest:rows[0],
      countStocks:sector.length, up:sector.filter(s=>s.change>0).length,
      average:sector.length ? sector.reduce((total,s)=>total+s.change,0)/sector.length : null
    }
  }).filter(c=>c.count>0).sort((a,b)=>b.current-a.current || b.latest.latest.localeCompare(a.latest.latest))
})
type Clue = (typeof clues.value)[number]
const clueFields = computed(() => {
  const fields: Record<string, (row: Clue) => string | number | null> = {
    题材:row=>row.name, 今日:row=>row.current, 近七日:row=>row.count,
    风险或澄清:row=>row.risks, 最新消息:row=>row.latest.latest
  }
  if (snapshot.value && clues.value.some(row=>row.countStocks)) {
    fields.上涨样本 = row => row.countStocks ? row.up / row.countStocks : null
    fields.样本均涨幅 = row => row.average
  }
  return fields
})
const news = computed(()=>items.value.filter(n=>{
  if (view.value==='notices' && !byCompany(n)) return false
  if (scope.value==='新闻' && byCompany(n)) return false
  if (topic.value && !n.topics.includes(topic.value)) return false
  if (scope.value==='风险' && !warnings(n)) return false
  if (scope.value==='官方' && n.evidence!=='交易所发布') return false
  if (scope.value==='今日' && n.latest.slice(0,10)!==today.value) return false
  const term=search.value.trim().toUpperCase()
  return [n,...n.others].some(a=>(a.title+' '+(a.excerpt??'')).toUpperCase().includes(term))
}))

function reset() {
  topic.value=''
  search.value=''
  scope.value=''
}

function readRoute() {
  const [name, query] = location.hash.split('?')
  if (name !== '#events') return
  const params = new URLSearchParams(query)
  const target = params.get('tab')
  const list = params.get('view')
  page.value = target === 'news' || target === 'ai' ? target : 'heat'
  view.value = list && Object.hasOwn(views, list) ? list as NewsView : 'clues'
  reset()
  topic.value = params.get('topic') ?? ''
  if (params.get('risk') === '1') scope.value = '风险'
}

function explore(name: string, target: NewsView = 'items', risk = false) {
  const params = new URLSearchParams({ tab:'news' })
  if (target !== 'clues') params.set('view',target)
  if (name) params.set('topic',name)
  if (risk) params.set('risk','1')
  const destination = '#events?' + params
  if (location.hash === destination) readRoute()
  else location.hash = destination
}

async function refresh(force = false) {
  if (busy.value) return
  busy.value = true
  trouble.value = ''
  try {
    const data = await api<Feed>('events', force)
    if (!force && data.checked !== feed.value?.checked) result.value=''
    feed.value = data
    if (force) result.value = data.busy ? '已有采集任务运行中' : '本次新增 ' + data.added + ' 条'
    if (data.failures?.length) trouble.value = data.failures.join('、') + ' 未更新，保留历史记录'
  } catch {
    trouble.value = '无法读取题材消息，请重试'
  } finally {
    busy.value=false
  }
}

// 盘中样本只在新闻分组中作对照，不使用过往交易日的涨跌。
async function loadStudy() {
  if (page.value !== 'news' || view.value !== 'clues') return
  const study = await api<StudyResponse>('study').catch(() => undefined)
  report.value = study?.report ?? undefined
}

async function readModel() {
  aiError.value = ''
  try {
    info.value = await api('briefing')
    return info.value?.configured
  } catch (e) {
    aiError.value = String(e)
    return false
  }
}

async function generate() {
  if (generating.value) return
  generating.value = true
  try {
    if (await readModel()) brief.value = await api<Brief>('briefing',true)
  } catch (e) {
    aiError.value=String(e)
  } finally {
    generating.value=false
  }
}

readRoute()
watch(page, active => {
  if (active === 'ai') {
    if (!info.value && !generating.value) void readModel()
  } else if (!feed.value) void refresh()
}, {immediate:true})
watch([page, view], loadStudy, {immediate:true})

let timer: number
onMounted(() => {
  window.addEventListener('hashchange',readRoute)
  timer = window.setInterval(() => {
    if (document.hidden || page.value === 'ai') return
    if (page.value === 'heat') void loadHeat()
    void refresh()
    void loadStudy()
  },60000)
})
onUnmounted(() => {
  window.removeEventListener('hashchange',readRoute)
  window.clearInterval(timer)
})

const related = computed(() => menu.value.includes(topic.value) ? feed.value!.topics[topic.value] : [])
const industries = computed(() => (sectorRows.value ?? [])
  .filter(s=> !topic.value || related.value.some(key=>s.sector.includes(key)))
  .map(s=>({...s, picks:aligned.value ? (props.official?.items??[]).filter(p=>p.industry===s.sector) : []}))
  .sort((a,b)=>b.stocks-a.stocks || b.hits-a.hits))
const maximum = computed(() => industries.value[0]?.stocks || 1)
async function loadHeat(force = false) {
  if (sectorBusy.value) return
  sectorBusy.value = true
  sectorError.value = ''
  try {
    const report = await api<HeatReport>('sectors/latest', force)
    sectors.value = report
    sectorError.value = report.warning
  } catch {
    sectorError.value = sectors.value ? '刷新失败，保留上次结果' : '无法读取涨停池，请重试'
  } finally {
    sectorBusy.value = false
  }
}

watch(page, active => {
  if (active === 'heat') void loadHeat()
}, {immediate:true})

function resumeHeat() {
  if (!document.hidden && page.value === 'heat') void loadHeat()
}
onMounted(() => document.addEventListener('visibilitychange', resumeHeat))
onUnmounted(() => document.removeEventListener('visibilitychange', resumeHeat))
</script>

<template>
  <nav class="workspace-tabs" aria-label="题材追踪视图">
    <a v-for="item in pages" :key="item.key" :href="item.href"
      :aria-current="page===item.key?'page':undefined">{{ item.label }}</a>
  </nav>

  <section v-if="page==='heat'" class="events" aria-label="行业热度">
    <div class="actions">
      <h2>涨停股分布</h2>
      <div class="segment" role="group" aria-label="涨停统计范围">
        <button :aria-pressed="singleDay" @click="singleDay=true">最新交易日</button>
        <button :aria-pressed="!singleDay" @click="singleDay=false">近 5 个交易日</button>
      </div>
      <span v-if="sectors?.days.length">{{ singleDay ? heatDay : sectors.days[0]+' 至 '+heatDay }}</span>
      <SelectField v-if="menu.length" class="right">
        <select v-model="topic" aria-label="关联题材">
          <option value="">全部题材</option>
          <option v-for="name in menu" :key="name" :value="name">{{ name }}</option>
        </select>
      </SelectField>
      <button :disabled="sectorBusy" aria-label="刷新涨停池" @click="loadHeat(true)">
        <RefreshCw :size="15"/>{{ sectorBusy ? '刷新中' : '刷新' }}
      </button>
      <a v-if="topic" :href="'#events?tab=news&view=items&topic='+encodeURIComponent(topic)">查看对应消息</a>
    </div>
    <p v-if="sectorError" role="alert" class="notice warn">{{ sectorError }}</p>
    <p class="hint" v-if="sectors && heatDay">
      {{ sectors.source==='archive' ? '历史归档' : sectors.source==='intraday' ? '盘中快照' : '收盘涨停池' }}
      <template v-if="sectors.updated"> · {{ short(sectors.updated) }} 更新</template>
      · 东方财富沪深主板（剔除 ST） · 股数去重，次数含重复上榜。
      <template v-if="aligned">按行业名称关联同日{{ rankingLabel }}。</template>
      <template v-else-if="official?.day">排名截至 {{ official.day }}，与涨停池日期不同，暂不关联。</template>
      <span v-if="topic">行业关键词 {{ related.join('、') || '未找到' }}。</span>
    </p>
    <DataList label="历史涨停池" :items="industries" :identify="s=>s.sector" :reset="topic+heatDay+singleDay"
      mobile-sort :empty="!sectors && sectorBusy ? '正在读取涨停池…' : sectorError || (topic ? '没有匹配的行业，请切换题材' : '当前暂无主板涨停股')"
      :fields="{行业:s=>s.sector, 涨停股数:s=>s.stocks, 涨停次数:s=>s.hits, 活跃天数:s=>s.days, [rankingLabel]:s=>s.picks.length}">
      <template #行业="{row}"><strong>{{ row.sector }}</strong></template>
      <template #涨停股数="{row}">
        <span class="heat"><progress aria-hidden="true" :max="maximum" :value="row.stocks"/>{{ row.stocks }}</span>
      </template>
      <template #[rankingLabel]="{row}">
        <a v-for="p in row.picks" :key="p.code" :href="'#quotes?code='+p.code+'&day='+heatDay">{{ p.name }} · 第 {{ p.rank }} 名 </a>
        <span v-if="!row.picks.length">—</span>
      </template>
    </DataList>
  </section>

  <section v-else-if="page==='news'" class="events" aria-label="新闻事件">
    <div class="actions">
      <SelectField>
        <select :value="view" aria-label="新闻视图" @change="explore('',($event.target as HTMLSelectElement).value as NewsView)">
          <option v-for="(label,key) in views" :key="key" :value="key">{{ label }}</option>
        </select>
      </SelectField>
      <span v-if="feed">近七日 {{ feed.raw_count }} 条原文，合并后 {{ items.length }} 件</span>
      <a class="right" href="#events?tab=news&view=sources" v-if="feed && view!=='sources'">{{ successes }} / {{ channels.length }} 个频道更新成功</a>
      <a v-if="feed" href="#tasks" :class="{right:view==='sources'}">{{ feed.enabled?'每 5 分钟采集':'自动采集已关' }}</a>
      <button class="primary" :disabled="busy" @click="refresh(true)"><RefreshCw :size="15"/>{{ busy?'读取中':'立即采集' }}</button>
    </div>
    <p v-if="feed" class="hint">
      最近收录 {{ short(feed.updated) }}　<span v-if="feed.checked!==feed.updated">上次检查 {{ short(feed.checked) }}　</span>{{ result }}
      仅覆盖部分公开栏目，媒体报道未经独立核实。
    </p>
    <p v-if="trouble" role="alert" class="notice warn">{{ trouble }}</p>
    <template v-if="view==='clues'">
      <p class="hint">按今日去重事件数排序，点击题材查看来源。
        <template v-if="snapshot">行情样本来自 <a href="#study">{{ snapshot.observed }} 盘中扫描</a>，不推断消息影响。</template>
        <template v-else>暂无当日盘中样本。</template>
      </p>
      <DataList label="题材线索" :items="clues" :identify="c=>c.name" mobile-sort
        :empty="busy?'正在读取':'暂无线索，可立即采集或查看采集来源'"
        :key="Object.keys(clueFields).length" :fields="clueFields">
        <template #题材="{row}"><button class="topic" @click="explore(row.name)">{{ row.name }}</button></template>
        <template #风险或澄清="{row}"><button v-if="row.risks" class="risk" @click="explore(row.name,'items',true)">{{ row.risks }} 件</button><span v-else>—</span></template>
        <template #最新消息="{row}">
          <a class="headline" :href="row.latest.link" target="_blank" rel="noopener noreferrer">{{ row.latest.title }} ↗</a>
          <small>{{ short(row.latest.published).slice(5) }}　{{ row.latest.source }} · {{ row.latest.status }}
            <span :class="{risk:warnings(row.latest)}">{{ row.latest.tone }}</span>
          </small>
        </template>
        <template #上涨样本="{row}">{{ row.countStocks? row.up+' / '+row.countStocks:'—' }}</template>
        <template #样本均涨幅="{row}">{{ row.average===null?'—':row.average.toFixed(2)+'%' }}</template>
      </DataList>
    </template>
    <template v-else-if="view==='sources'">
      <p class="hint">每个频道仅采集最新一页，深交所公告只取今昨最新 50 条。频道成功不代表完整覆盖。<a href="#logs?kind=news">执行日志</a></p>
      <DataList label="采集来源" mobile-sort :items="channels" :identify="c=>c.channel"
        :fields="{来源:c=>c.source, 频道:c=>c.channel, 本轮:c=>c.error || (c.checked?'成功':'未检查'), 收到条数:c=>c.received, 七日收录:c=>c.stored, 最新发布:c=>c.newest, 最近成功:c=>c.success}">
        <template #最新发布="{row}">{{ short(row.newest) }}</template>
        <template #最近成功="{row}">{{ short(row.success) }}</template>
      </DataList>
    </template>
    <template v-else-if="view==='calendar'">
      <p class="hint">未来两周的公开预告和标题中明确写出的活动。日期可能调整，点击原文确认。</p>
    <DataList label="近期日程" mobile-sort :items="feed?.calendar ?? []" :identify="e=>e.link"
      :fields="{日期:e=>e.date, 类型:e=>e.status, 公开预告:e=>e.title, 观察题材:e=>e.topics.join('、')}">
      <template #日期="{row}">{{ row.date }}{{ row.end===row.date?'':' 至 '+row.end.slice(5) }}</template>
      <template #公开预告="{row}"><a :href="row.link" target="_blank" rel="noopener noreferrer">{{ row.title }} ↗</a></template>
      <template #观察题材="{row}"><button v-for="name in row.topics" :key="name" @click="explore(name)">{{ name }}</button></template>
    </DataList>
    </template>
    <template v-else-if="showArticles">
      <div class="list-filters">
        <SelectField>
          <select v-model="topic" aria-label="观察题材">
            <option value="">全部题材</option>
            <option v-for="name in menu" :key="name" :value="name">{{ name }}</option>
          </select>
        </SelectField>
        <SelectField>
          <select v-model="scope" aria-label="消息筛选">
            <option value="">全部记录</option>
            <option value="今日">今天发布</option>
            <option value="风险">风险或澄清</option>
            <option v-if="view==='items'" value="新闻">排除公司公告</option>
            <option v-if="view==='items'" value="官方">仅交易所发布</option>
          </select>
        </SelectField>
        <input type="search" aria-label="搜索消息" placeholder="搜索标题或摘要" v-model="search">
        <button v-if="topic || search || scope" @click="explore('',view)">重置</button>
        <a v-if="topic" :href="'#events?topic='+encodeURIComponent(topic)">查关联行业</a>
      </div>
      <p class="hint">{{ view==='notices'?'仅深交所近期部分披露，点击标题打开公告 PDF。':'' }}标题倾向仅按措辞判断，不能预测股价。</p>
        <DataList label="消息明细" :items="news" :identify="n=>n.link" :reset="topic+search+scope+view" :mobile-sort="true"
          empty="没有匹配的消息，试试重置筛选或更新来源"
          :fields="{发布时间:n=>n.published, 消息与原文:n=>n.title, 来源:n=>n.source, 题材依据:n=>n.topics.join('、'), 标题倾向:n=>n.tone}">
          <template #发布时间="{row}">{{ short(row.published) }}<small>首见 {{ short(row.first_seen).slice(5) }}</small></template>
          <template #消息与原文="{row}">
            <a class="headline" :href="row.link" target="_blank" rel="noopener noreferrer">{{ row.title }} ↗</a>
            <details v-if="row.excerpt || row.others.length">
              <summary>{{ row.excerpt?'查看摘要':'' }} {{ row.others.length?'同一事件共 '+row.reports+' 篇':'' }}</summary>
              <p v-if="row.excerpt">{{ row.excerpt }}<small>摘要收录于 {{ short(row.excerpt_seen) }}</small></p>
              <div v-for="a in row.others" :key="a.link">
                <a :href="a.link" target="_blank" rel="noopener noreferrer">{{ a.title }} ↗</a>
                <small>{{ a.source }} · {{ a.channel }}　发布 {{ short(a.published) }}　首见 {{ short(a.first_seen) }}</small>
              </div>
            </details>
          </template>
          <template #来源="{row}">{{ row.source }} · {{ row.channel }}<small :class="{risk:row.status==='传闻或澄清'}">{{ row.status }}</small></template>
          <template #题材依据="{row}">
            <span v-if="!row.topics.length">—</span>
            <small v-for="name in row.topics" :key="name"><button class="topic" @click="explore(name,view)">{{ name }}</button> {{ row.basis }}含「{{ row.matches[name] }}」</small>
          </template>
          <template #标题倾向="{row}"><span :class="{risk:warnings(row)}">{{ row.tone }}</span><small>{{ row.cue }}</small></template>
        </DataList>
    </template>
  </section>

  <section v-else class="events ai" aria-label="AI 观察计划">
    <div class="actions">
      <h2>题材研判</h2>
      <span>{{ info ? info.configured ? modelLabel(info) : '未配置 OpenAI' : aiError ? '配置读取失败' : '正在读取配置…' }}</span>
      <button class="primary right" :disabled="generating" @click="generate">
        <Sparkles :size="15"/>{{ generating?'生成中…':brief?'重新生成':'生成观察计划' }}
      </button>
    </div>
    <p class="hint">根据<a href="#events?tab=news">公开消息</a>整理确认和放弃条件。生成时会向 OpenAI 发送公开标题、时间、来源及标签，可能产生费用，不触发交易。</p>
    <p v-if="aiError" role="alert" class="notice warn">{{ aiError }}</p>
    <p v-else-if="info && !info.configured" class="notice warn">请在 backend/.env 填写 OPENAI_API_KEY，保存后再生成。</p>
    <div class="ideas" v-if="brief">
      <small>资料截至 {{ short(brief.as_of) }}，由 {{ modelLabel(brief) }} 生成。请核对原文。</small>
    <p v-if="!brief.ideas.length">现有材料不足以形成可核对的题材计划。</p>
    <article v-for="idea in brief.ideas" :key="idea.topic">
      <button class="idea-topic" @click="explore(idea.topic)">{{ idea.topic }}</button>
      <p>公开来源　<a :href="idea.link" target="_blank" rel="noopener noreferrer">{{ idea.title }} ↗</a></p>
      <small>
        <span v-if="idea.published">发布 {{ short(idea.published) }}　</span>
        <span v-if="idea.first_seen">首次收录 {{ short(idea.first_seen) }}　</span>
        <span v-if="idea.event_day">活动日 {{ idea.event_day }}</span>
      </small>
      <p><b>模型推断</b>{{ idea.rationale }}</p>
      <p><b>确认条件</b>{{ idea.confirm }}</p><p><b>放弃条件</b>{{ idea.avoid }}</p>
    </article>
    </div>
  </section>
</template>

<style scoped>
.actions { padding:16px 18px 10px; gap:10px 14px; flex-wrap:wrap }
.segment { display:flex; gap:2px; padding:3px; border-radius:8px; background:var(--soft) }
.segment button { background:transparent; border:0; padding:6px 10px; color:var(--muted); font-size:13px; min-height:30px }
.segment button[aria-pressed=true] { color:var(--accent); background:var(--panel, var(--bg)); box-shadow:0 1px 4px #14315520 }
.right { margin-left:auto }
.actions a, .list-filters a { font-size:13px }
.heat { display:inline-flex; align-items:center; gap:12px; font-weight:600 }
progress { height:7px; width:clamp(72px,12vw,180px); border:0; border-radius:3px; overflow:hidden; background:var(--grid); appearance:none }
progress::-webkit-progress-bar { background:var(--grid) }
progress::-webkit-progress-value { background:var(--accent) }
progress::-moz-progress-bar { background:var(--accent) }
.ideas { border-top:1px solid var(--border); padding:12px 18px 18px }
.ideas p { line-height:1.85; margin-top:6px; color:var(--nav); max-width:78ch }
.ideas b { margin-right:1em; color:var(--ink) }
.idea-topic { color:var(--accent); font-weight:600; font-size:16px }
.idea-topic:hover { text-decoration:underline }
.notice { margin:0 18px 14px; font-size:13px; overflow-wrap:anywhere }
.hint,.actions span,small { font-size:13px; color:var(--muted) }
.hint { padding:0 18px 14px; line-height:1.8 }
.list-filters > button { padding:7px 12px; border-radius:6px; border:1px solid var(--border); color:var(--accent) }

input { border:1px solid var(--border); padding:7px 12px; border-radius:6px }
td button+button { margin-left:6px }
.headline { display:block; min-width:220px; max-width:500px; white-space:normal }
article { border-top:1px solid var(--border); padding-top:12px; margin-top:14px }
small { display:block; margin-top:4px; line-height:1.6; font-size:12px }
.list-filters { padding:0 18px 12px }
.events td .topic { color:var(--accent); font-weight:600; padding:4px 8px; border-color:transparent; background:var(--soft) }
.events :deep(td[data-field="最新消息"]),.events :deep([aria-label="题材线索"] th:nth-child(5)),.events :deep(td[data-field="消息与原文"]) { text-align:left }
.headline { color:var(--ink); line-height:1.6; font-weight:500; text-align:left }
.headline:hover { color:var(--accent) }
.risk { color:var(--amber); font-weight:600 }
details { white-space:normal; max-width:480px; line-height:1.7; margin-top:6px }
details p, details div { padding:8px 10px; margin:6px 0; background:var(--tint) }
summary { color:var(--accent); cursor:pointer; font-size:12px; padding:2px 0; background:none; width:fit-content }
@media(max-width:600px) {
  .events :deep(table) { width:100%; min-width:0; table-layout:fixed }
  .events :deep(thead) { display:none }
  .events :deep(tbody tr) { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); padding:10px; border-top:1px solid var(--border) }
  .events :deep(tbody td) { padding:5px 6px; border:0; white-space:normal; text-align:left; overflow-wrap:anywhere }
  .events :deep(tbody td::before) { content:attr(data-field); font-size:12px; color:var(--muted); margin-right:6px }
  .events :deep(td:is([data-field="消息与原文"],[data-field="最新消息"],[data-field="公开预告"],[data-field="题材依据"])) { grid-column:1/-1 }
  .events :deep(td:is([data-field="消息与原文"],[data-field="最新消息"],[data-field="公开预告"])::before) { display:none }
  .headline { min-width:0; overflow-wrap:anywhere }
  .actions { padding:12px; gap:10px }
  .right { margin-left:0 }
  .hint,.list-filters { padding-inline:12px }
  .workspace-tabs a { padding-inline:9px }
  .events :deep(td[data-field="行业"]), .events :deep(td[data-field="正式入选"]), .events :deep(td[data-field="每日推荐"]) { grid-column:1/-1 }
  .heat { gap:6px }
  progress { width:44px }
  input { max-width:100% }
  small { white-space:normal }
}
</style>
