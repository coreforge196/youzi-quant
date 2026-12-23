<script setup lang="ts">
/** 将当前有效的模拟条件与等待、失效和过期分开，不提交任何委托。 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Radar } from 'lucide-vue-next'
import { api, percent, tone, type Status } from '@/market'
import type { IntradayStrategy } from '@/strategy'
import OutlookPanel from '@/OutlookPanel.vue'
import { useIndustry } from '@/industry'
import IndustryFilter from '@/IndustryFilter.vue'
import IndustryEvidence from '@/IndustryEvidence.vue'
import DataList from '@/DataList.vue'
import MarketChart from '@/MarketChart.vue'
import MinuteChart from '@/MinuteChart.vue'

interface Candidate {
  code:string
  name:string
  state:string
  reason:string
  time:string|null
  price:number|null
  change:number|null
  peak:number|null
  score:number|null
  previous?:number
  opening?:number
  old_price?:number
  old_time?:string
  support?:number
  pressure?:number
  ratio?:number
  floor?:number
  cap?:number
  peak_limit?:number
  valid_for?:number
  strength?:{active:number; amount:number; buy_days:number|null; distance:number}|null
  prelaunch?:boolean
}
interface Screen {
  industry?:import('@/industry').IndustrySnapshot
  day:string
  session:number
  clock:string
  band:number[]
  observed:string|null
  prior:string
  scan_id:number
  valid:number
  total:number
  active_coverage?:number
  previous_scan:string|null
  rows:Candidate[]
  warning?:string
}
const props=defineProps<{status:Status,running:boolean,strategy:IntradayStrategy}>()
const emit=defineEmits<{scan:[]}>()
const descriptions={
  momentum:'在主板基础池中找涨幅至少 1%、高于开盘价、日内最高涨幅低于 3% 的股票。',
  rebound:'只看昨日强势回调名单中，今天高于开盘价且涨幅达到 1%、最高涨幅低于 3% 的股票。',
  breakout:'前五日收盘区间振幅不超过 6%、均量较此前五日减少至少 20%，等待现价突破前五日最高收盘价。'
}
const result=ref<Screen>()
const error=ref('')
const query=ref('')
const filter=ref('全部')
const focus=ref('')
const stage=ref(props.strategy==='breakout'?'启动前观察':'全部形态')
const observing = computed(() => stage.value === '启动前观察')
const stages=['启动前观察','已突破确认','全部形态']
function switchStage(value:string){
  stage.value=value
  filter.value='全部'
  query.value=''
  focus.value=''
}
const chart=ref(false)
const tick=ref(Date.now())
const received=ref(0)
let request=0
const latest=computed(()=>props.status.jobs.find(j=>j.kind==='discovery'))
async function refresh(){
  const id=++request
  const start=Date.now()
  try{
    const response=await api<Screen>('entry?strategy='+props.strategy)
    if(id!==request) return
    result.value=response
    received.value=start
    tick.value=Date.now()
    error.value=''
  }catch(e){
    if(id===request){ error.value=String(e);result.value=undefined }
  }
}
watch([()=>latest.value?.id,()=>latest.value?.state,()=>props.status.plan?.min_fen,()=>props.status.plan?.max_fen],
  ()=>{void refresh()},{immediate:true})
const clock=window.setInterval(()=>{tick.value=Date.now()},1000)
function onVisible(){
  tick.value=Date.now()
  if(!document.hidden) void refresh()
}
document.addEventListener('visibilitychange',onVisible)
const timer=window.setInterval(()=>{if(!document.hidden) void refresh()},15000)
onBeforeUnmount(()=>{document.removeEventListener('visibilitychange',onVisible);request++;clearInterval(clock);clearInterval(timer)})
const expiry=computed(()=>{
  const rows=result.value?.rows ?? []
  return rows.filter(r=>r.valid_for && tick.value-received.value>=r.valid_for*1000).map(r=>r.code).join(',')
})
const all=computed(()=>{
  const expired=new Set(expiry.value.split(','))
  return (result.value?.rows??[]).map(r=>expired.has(r.code)?{...r,state:'需刷新',reason:'报价已过期，请重新扫描确认'}:r)
})
/** 只决定核对顺序，同等距离先看缩量更明显的，再按代码排序。 */
function distance(row:Candidate) {
  if (!row.price || !row.floor) return null
  const price = Math.round(row.price * 100)
  return (Math.round(row.floor * 100) - price) * 100 / price
}
function compareDistance(a:Candidate, b:Candidate) {
  return (distance(a) ?? Infinity) - (distance(b) ?? Infinity)
    || (a.ratio ?? Infinity) - (b.ratio ?? Infinity)
    || a.code.localeCompare(b.code)
}
const reviewing=computed(()=>result.value?.session===0)
const sessionHint=computed(()=>{
  const clock=result.value?.clock??''
  if (!reviewing.value) return ''
  if (clock>'11:30:00' && clock<'13:00:00') {
    return '午间休市，显示上午快照。13:00 后按午盘新报价重新确认，不沿用上午信号。'
  }
  return clock>='15:00:00'?'今日已收盘，以下为当日快照。可切换到收盘选股。':'尚未开盘，09:30 后再核对盘中信号。'
})
const candidates=computed(()=>{
  if (observing.value) {
    return all.value.filter(r => r.prelaunch && (r.state==='待确认'||(reviewing.value && r.state==='仅回看'))).sort(compareDistance)
  }
  if(stage.value==='已突破确认') return all.value.filter(r=>r.state==='模拟触发')
  return all.value
})
const counts=computed(()=>{
  const values:Record<string,number>={全部:candidates.value.length,模拟触发:0,待确认:0,已失效:0}
  for(const r of candidates.value) values[r.state]=(values[r.state]??0)+1
  return values
})
watch(counts,()=>{if(!(filter.value in counts.value)) filter.value='全部'})
const industry=useIndustry(()=>result.value?.observed, ()=>candidates.value, ()=>result.value?.industry)
const rows=computed(()=>industry.rankCandidates(candidates.value.filter(r=>industry.matches(r.code) && (filter.value==='全部'||filter.value===r.state)
  && (r.name+r.code).includes(query.value.trim())),r=>(result.value?.active_coverage==null || !!r.strength)
    && (reviewing.value?r.state==='仅回看':['待确认','模拟触发'].includes(r.state))))
const selected=computed(()=>rows.value.find(r=>r.code===focus.value)??rows.value[0])
function align(items:Candidate[]){
  if(items.length&&!items.some(r=>r.code===focus.value)) focus.value=items[0].code
}
const watchFields = {
  股票: (r:Candidate) => r.name,
  现价: (r:Candidate) => r.price,
  距突破: distance,
  缩量幅度: (r:Candidate) => r.ratio == null ? null : (1-r.ratio)*100,
  报价时间: (r:Candidate) => r.time
}
const fields={
  股票:(r:Candidate)=>r.name,进场观察:(r:Candidate)=>r.state,现价:(r:Candidate)=>r.price,
  涨幅:(r:Candidate)=>r.change,报价时间:(r:Candidate)=>r.time,观察分:(r:Candidate)=>r.score
}
function changeFilter(key:string) {
  filter.value=key
  focus.value=''
  if (!['全部','待确认','模拟触发'].includes(key)) industry.recommended=false
}
function run(){
  filter.value='全部'
  query.value=''
  focus.value=''
  emit('scan')
}
</script>
<template>
  <div class="today-bar actions">
    <b v-if="result">{{ result.day }} 今日行情</b>
    <span v-if="result?.observed">扫描完成 {{ result.observed.slice(11) }} · 有效 {{ result.valid }} / {{ result.total }} 只</span>
    <a href="#screener?strategy=active">活跃强股与买入榜</a>
    <a href="#tasks">{{ status.discovery_enabled?'自动扫描已开启':'设置自动扫描' }}</a>
    <button class="primary" :disabled="running" @click="run"><Radar :size="16"/>扫描今日行情</button>
  </div>
  <p v-if="error" class="notice warn" role="alert">{{ error }}</p>
  <p v-if="latest && latest.state!=='success'" class="notice">{{ latest.message }} · 下方仅显示已完成记录</p>
  <div v-if="strategy==='breakout'" class="stage filters">
    <button v-for="item in stages" :key="item" :aria-pressed="stage===item" @click="switchStage(item)">{{ item }}</button>
  </div>
  <div v-else class="stage">
    <a href="#screener?strategy=breakout">只看启动前观察 →</a>　当前看当日转强，可能包含前期已大涨的股票。
  </div>
  <p v-if="result?.observed && sessionHint" class="notice" role="status">北京时间 {{ result.clock }}　{{ sessionHint }}
    <a v-if="result.clock>='15:00:00'" href="#screener?strategy=close">收盘选股</a>
  </p>
  <details v-if="result" class="rules">
    <summary>{{ observing ? '为什么是这些股票？' : '筛选条件与报价时效' }}</summary>
    <p v-if="stage==='启动前观察'">此前 20 日须有连续核验的增量日线。现价距前 20 日最高收盘不超过 3%，近 5 日涨幅不超过 5%，近 20 日不超过 12%，距近 20 日低点不超过 15%。只供观察。</p>
    <p>{{ descriptions[strategy] }} 价格范围 {{ result.band.join('–') }} 元。</p>
    <p>盘中观察用于研究量价变化。正式推荐和模拟核验以逆势补位的收盘排名为准。</p>
    <p>模拟触发需同一交易时段内两轮确认，间隔不超过 10 分钟，有新增成交且价格未回落。仅供研究，不下单。</p>
    <p v-if="result.previous_scan">对比 {{ result.previous_scan.slice(11) }} 和 {{ result.observed?.slice(11) }} 两轮。<template v-if="!observing">按状态、观察分、代码排序，观察分不代表上涨概率。</template></p>
  </details>
  <p v-if="!result && !error" class="empty">核对今日行情…</p>
  <p v-else-if="result && !result.observed" class="notice warn">当前价格范围今天还没有扫描记录。交易日开盘后点击“扫描今日行情”，约 3 分钟后再扫一次。不同价格范围的记录分开保存。</p>
  <p v-else-if="result?.warning" class="notice warn">{{ result.warning }}</p>
  <div v-else-if="result" class="layout-today">
    <section>
      <div class="top">
        <h2 v-if="observing">等待突破 · {{ candidates.length }}</h2>
        <h2 v-else>{{ stage==='全部形态'?'今日候选':stage }} · {{ candidates.length }}</h2>
        <input v-model="query" type="search" aria-label="搜索今日候选" placeholder="股票名称或代码"/>
      </div>
      <p v-if="observing && candidates.length" class="order-info">同档先看离突破价最近的，距离相同先看缩量更明显的。顺序不代表上涨概率。</p>
      <div v-if="stage==='全部形态'" class="filters">
        <button v-for="(count,key) in counts" :key="key" :aria-pressed="filter===key"
          @click="changeFilter(String(key))">{{ key }} {{ count }}</button>
      </div>
      <p v-if="stage!=='全部形态' && !candidates.length" class="hint">
        <template v-if="reviewing">这类形态暂无可回看的快照，可切换到全部形态。</template>
        <template v-else-if="all.some(row=>row.state==='需刷新')">有效报价不足，{{ status.discovery_enabled?'等待自动扫描。':'请重新扫描。' }}</template>
        <template v-else>暂无符合条件的股票，等待下一轮核验。</template>
      </p>
      <p v-else-if="!all.length" class="hint">本轮没有符合该策略的候选，可切换其他策略查看。</p>
      <p v-else-if="stage==='全部形态' && !counts.模拟触发" class="hint">
        <template v-if="reviewing">当前不触发模拟买入。</template>
        <template v-else-if="counts.需刷新 || counts.仅回看">
          {{ (counts.需刷新??0)+(counts.仅回看??0) }} 只报价跨时段或已过期，需重新核对。
          <span v-if="latest?.state==='running'">正在扫描，完成后自动更新。</span>
          <template v-else>
            <span v-if="status.discovery_enabled">已开启自动扫描，等待下一轮有效报价。</span>
            <button class="rescan" :disabled="running" @click="run">立即重新扫描</button>
          </template>
        </template>
        <template v-else-if="!result.previous_scan">当前价格范围今天只扫了一轮，约 3 分钟后再扫一次即可对比。</template>
        <template v-else>暂无通过两轮确认的股票。</template>
      </p>
      <IndustryFilter :model="industry" intraday :reviewing="reviewing"/>
      <DataList :key="stage" label="今日候选" :items="rows" :initial-size="10" :fields="observing ? watchFields : fields" :identify="r=>r.code" :reset="stage+filter+query+industry.recommended+industry.sector+industry.topic+industry.strong"
        @page-rows="align" :empty="industry.recommended?'没有有效观察对象，可切换完整名单回看':'当前筛选下没有候选'">
        <template #股票="{row}"><button class="name" :aria-pressed="row.code===selected?.code" @click="focus=row.code">{{ row.name }} <small>{{ row.code }}</small></button></template>
        <template #进场观察="{row}"><span :class="{confirmed:row.state==='模拟触发'}">{{ row.state }}</span></template>
        <template #现价="{row}">{{ row.price?.toFixed(2)??'—' }}</template>
        <template #距突破="{row}">{{ distance(row)?.toFixed(2) ?? '—' }}%</template>
        <template #缩量幅度="{row}">{{ watchFields.缩量幅度(row)?.toFixed(0) ?? '—' }}%</template>
        <template #涨幅="{row}"><b :class="tone(row.change)">{{ percent(row.change) }}</b></template>
        <template #观察分="{row}">{{ row.score?.toFixed(1)??'—' }}</template>
      </DataList>
      <div v-if="!reviewing && observing && selected && selected.floor && selected.pressure" class="decision">
        <h3>{{ selected.name }} · 盘中买点预判 · 等待确认</h3>
        <dl>
          <dt>为什么看</dt>
          <dd>近五日均量较此前五日减少 {{ watchFields.缩量幅度(selected)?.toFixed(0) }}%，现价尚未突破五日收盘高点 {{ selected.pressure.toFixed(2) }} 元。</dd>
          <dt>等什么</dt>
          <dd>本时段到 {{ selected.floor.toFixed(2) }} 元（还差 {{ distance(selected)?.toFixed(2) }}%）后，还要核对两轮报价，有新增成交且价格未回落。可在「已突破确认」搜索代码 {{ selected.code }}。</dd>
          <dt>何时失效</dt>
          <dd>跌破五日支撑 {{ selected.support?.toFixed(2) }} 元、突破后回落，或日内最高价达到 {{ selected.peak_limit?.toFixed(2) }} 元，均不通过本轮确认。</dd>
        </dl>
      </div>
    </section>
    <section v-if="selected" class="evidence">
      <div class="top">
        <h2>{{ selected.name }} <small>{{ selected.code }}</small></h2>
        <b :class="tone(selected.change)">{{ selected.price?.toFixed(2)??'—' }}　{{ percent(selected.change) }}</b>
      </div>
      <p v-if="selected.strength" class="note">近 20 日强势 {{ selected.strength.active }} 天 · 五日均额 {{ selected.strength.amount }} 亿 · {{ selected.strength.buy_days==null?'公开买入榜未齐':'活跃营业部买入榜 '+selected.strength.buy_days+' 天' }}</p>
      <p v-else-if="result.active_coverage!=null" class="note">未通过活跃强股条件，仅供复核。</p>
      <IndustryEvidence :model="industry" :code="selected.code"/>
      <div v-if="!reviewing && selected.state==='模拟触发'" class="actions preview-buy"><a :href="'#quotes?code='+selected.code+'&day='+result.prior">查看个股行情</a></div>
      <div v-if="!observing || reviewing" class="note" :class="{warning:selected.state!=='模拟触发'}">
        <strong>{{ selected.state }}</strong> · {{ selected.reason }}
        <p v-if="selected.old_time">上一轮 {{ selected.old_time }} 为 {{ selected.old_price?.toFixed(2) }} 元，本轮 {{ selected.time }} 为 {{ selected.price?.toFixed(2) }} 元。</p>
      </div>
      <div v-if="!observing && selected.floor && selected.cap" class="conditions">
        <p v-if="selected.pressure">五日支撑 {{ selected.support?.toFixed(2) }} · 压力 {{ selected.pressure.toFixed(2) }} · 缩量比 {{ selected.ratio?.toFixed(2) }}</p>
        <p v-else>昨收 {{ selected.previous?.toFixed(2) }} · 开盘 {{ selected.opening?.toFixed(2) }} · 日内最高涨幅 {{ percent(selected.peak) }}</p>
        <p v-if="selected.floor<=selected.cap">价格条件 <b>{{ selected.floor.toFixed(2) }}～{{ selected.cap.toFixed(2) }} 元</b></p>
        <p>最高价达到 {{ selected.peak_limit?.toFixed(2) }} 元后，今天不再触发。条件边界仅供模拟观察。</p>
      </div>
      <div class="filters">
        <button v-if="strategy!=='breakout'" :aria-pressed="!chart" @click="chart=false">当日分时</button>
        <button :aria-pressed="chart||strategy==='breakout'" @click="chart=true">日 K 与最新报价</button>
      </div>
      <div v-if="!chart && strategy!=='breakout'" class="minute">
        <MinuteChart v-if="selected.price" :day="result.day" :code="selected.code" :scan="result.scan_id"/>
        <p v-else>暂无可核验报价。</p>
      </div>
      <MarketChart v-else live batch="" :code="selected.code" :day="result.prior"/>
      <OutlookPanel v-if="result.prior" :day="result.prior" :code="selected.code"/>
    </section>
  </div>
</template>
<style scoped>
.rescan { font-weight:600; padding:4px 10px; color:var(--accent); background:var(--panel); border:1px solid var(--border); border-radius:6px }
.preview-buy { padding:0 16px 12px }
.today-bar,.top,.filters { display:flex; align-items:center; flex-wrap:wrap; gap:10px }
.today-bar { margin-bottom:14px; color:var(--muted); font-size:13px }
.today-bar b,.conditions b { color:var(--ink) }
.today-bar a { margin-left:auto }
.rules,.conditions,.hint,.minute { font-size:13px; line-height:1.8; color:var(--muted); padding:12px 16px }
.order-info { padding:0 16px 14px; font-size:13px; line-height:1.65; color:var(--muted) }
.decision { padding:18px 16px; border-top:1px solid var(--border) }
.decision h3 { margin:0 0 14px; font-size:15px }
.decision dl { display:grid; grid-template-columns:auto 1fr; gap:12px 15px; margin:0; font-size:14px; line-height:1.75 }
.decision dt { color:var(--muted) }
.decision dd { margin:0 }
.rules { margin-bottom:14px; padding:4px 0; background:none; border:0 }
.rules summary { cursor:pointer; font-weight:400; color:var(--muted); padding:4px 0; background:none }
.stage { font-size:14px; color:var(--muted); padding:4px 0 8px }
.stage button { padding:8px 14px; font-size:14px; border:1px solid transparent }
.stage button[aria-pressed=true] { background:var(--panel); border-color:var(--border) }
.layout-today { display:grid; grid-template-columns:minmax(535px,1.2fr) minmax(400px,1fr); gap:16px; align-items:start }
.top { padding:16px; justify-content:space-between }
.top>b { font-size:19px }
small { font-size:12px; font-weight:400; color:var(--muted) }
input { border:1px solid var(--border); border-radius:6px; padding:7px 10px; width:175px }
.filters { padding:0 14px 12px; gap:3px }
.filters button { color:var(--nav); border-radius:6px; font-size:13px; padding:6px 8px }
button[aria-pressed=true],.confirmed,.note { background:var(--soft); color:var(--accent); font-weight:600 }
.note { margin:0 16px; border-radius:7px; padding:12px; line-height:1.7; font-weight:400 }
.note p { font-size:13px; margin-top:5px }
.warning,.hint { color:var(--amber); background:var(--warm) }
.confirmed { border-radius:5px; padding:4px }
.name { display:inline-flex; border:0; gap:5px; padding:6px }
.layout-today :deep(td),.layout-today :deep(th) { padding-inline:8px }
@media(max-width:1240px){.layout-today{grid-template-columns:minmax(0,1fr)}.evidence{grid-row:auto}}
</style>
