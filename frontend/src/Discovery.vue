<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
/** 扫描范围、首次触发与随后的状态分开展示，不联动收盘选股与模拟盘。 */
import { computed, nextTick, ref, watch } from 'vue'
import { Radar } from 'lucide-vue-next'
import { api, percent, tone, type Status } from '@/market'
import { bounds, rankOrder, rating, reason, type Observation, type Results } from '@/discovery'
import DataList from '@/DataList.vue'
import MinuteChart from '@/MinuteChart.vue'
import WatchScore from '@/WatchScore.vue'
import WatchComparison from '@/WatchComparison.vue'

const props=defineProps<{status:Status,running:boolean}>()
const emit=defineEmits<{scan:[]}>()
const day=ref('')
const round=ref(0)
const data=ref<Results>()
const error=ref('')
const query=ref('')
const focus=ref('')
const detail=ref<HTMLElement>()
const filter=ref('仍符合')
function onPage(rows:Observation[]){
  if(rows.length && !rows.some(r=>r.code===focus.value)) focus.value=rows[0].code
}
async function selectStock(code:string){
  focus.value=code
  await nextTick()
  if(window.innerWidth<=1220) detail.value?.scrollIntoView({block:'start'})
}
const job=computed(()=>props.status.jobs.find(j=>j.kind==='discovery'))
const scan=computed(()=>data.value?.scan)
const all=computed(()=>Object.values(scan.value?.rows ?? {}).sort(rankOrder))
const labels={active:'仍符合',ended:'已失效',missing:'缺报价'}
const groups=computed(()=>{
  const active=all.value.filter(r=>r.state==='active')
  const pool:Record<string,Observation[]>={}
  if(scan.value?.rated) pool.已评分=active.filter(r=>rating(r)!=null)
  pool.仍符合=active
  if(scan.value?.tracked_available){
    pool.昨日名单外=active.filter(r=>!r.tracked)
    pool.昨日入选=active.filter(r=>r.tracked)
  }
  const unrated=active.filter(r=>r.rating && 'unavailable' in r.rating)
  if(unrated.length) pool.未评分=unrated
  pool.已失效=all.value.filter(r=>r.state==='ended')
  pool.缺报价=all.value.filter(r=>r.state==='missing')
  pool.全部=all.value
  return pool
})
const visible=computed(()=>(groups.value[filter.value] ?? []).filter(r=>
  (r.code+r.initial.name).includes(query.value.trim())))
const stock=computed(()=>visible.value.find(r=>r.code===focus.value) ?? visible.value[0])
const limits=computed(()=>stock.value && data.value ? bounds(stock.value,data.value.band) : undefined)
const fields={
  股票:(r:Observation)=>r.initial.name, 观察分:(r:Observation)=>rating(r)?.total, 首次发现:(r:Observation)=>r.first,
  现价:(r:Observation)=>r.current?.price, 涨幅:(r:Observation)=>r.current?.change,
  状态:(r:Observation)=>labels[r.state]
}
watch([day,round,()=>job.value?.id,()=>job.value?.state],async (_,__,cleanup)=>{
  let stale=false
  cleanup(()=>{stale=true})
  error.value=''
  try{
    const params=new URLSearchParams()
    if(day.value) params.set('day',day.value)
    if(round.value) params.set('scan_id',String(round.value))
    const response=await api<Results>('discovery?'+params)
    if(stale) return
    data.value=response
    if(!groups.value[filter.value]) filter.value='仍符合'
  }catch(e){ if(!stale) error.value=String(e) }
},{immediate:true})
watch(day,()=>{round.value=0; data.value=undefined; query.value=''; focus.value=''; filter.value='仍符合'})
function run(){
  day.value=''
  round.value=0
  emit('scan')
}
</script>
<template>
  <div class="actions bar">
    <SelectField>
      <select v-model="day" aria-label="观察日期">
        <option value="">最近交易日</option>
        <option v-for="d in data?.days" :key="d">{{ d }}</option>
      </select>
    </SelectField>
    <SelectField v-if="scan">
      <select v-model="round" aria-label="回看扫描时刻">
        <option :value="0">最新一轮</option>
        <option v-for="r in data?.rounds" :key="r.id" :value="r.id">{{ r.observed.slice(11) }}</option>
      </select>
    </SelectField>
    <span v-if="scan">{{ scan.observed }} 扫描完成 · 耗时 {{ scan.elapsed }} 秒</span>
    <a href="#study">策略复盘</a>
    <a href="#tasks">{{ status.discovery_enabled?'自动扫描已开启':'设置自动扫描' }}</a>
    <button class="primary" :disabled="running" @click="run"><Radar :size="16"/>扫描今日行情</button>
  </div>
  <p v-if="error" role="alert" class="notice warn">{{ error }}</p>
  <p v-if="job && job.state!=='success'" class="notice" :class="{warn:job.state==='failed'}">{{ job.message }} · 下方仅显示已完成的扫描</p>
  <section v-if="data" class="scope">
    <div v-if="scan" class="metrics">
      <span>主板基础池 <b>{{ scan.total }}</b></span>
      <span>范围内有效报价 <b>{{ scan.valid }}</b>（{{ (scan.valid*100/scan.total).toFixed(1) }}%）</span>
      <span>价格越界 <b>{{ scan.outside }}</b></span>
      <span>未核验 <b>{{ scan.missing }}</b></span>
      <span>本轮首次符合 <b>{{ scan.new }}</b></span>
      <span v-if="scan.rating_version">本轮评分 <b>{{ scan.rated }}</b></span>
    </div>
    <p>{{ scan?.prior || '上一交易日' }} 主板基础池 · 昨收和现价均在 {{ data.band.join('–') }} 元 · 现价高于开盘价 · 涨幅 ≥ 1% · 日内最高涨幅 &lt; 3%</p>
    <p>腾讯快照可能延迟，午休和收市后仅供回看。首次发现按扫描完成时间记录，{{ scan?.rating_version ? '默认按观察分从高到低排列，仅供研究，不代表上涨概率。' : '旧轮次保留原始顺序，不补算分数。' }}</p>
    <p v-if="scan && (round || scan.day!==data.today)" class="warning">正在回看 {{ scan.day }}，以下价格和状态均截至当次扫描。</p>
    <p v-if="scan && !scan.tracked_available" class="warning">开盘前没有上个交易日的正式名单，无法区分昨日入选和名单外。</p>
    <WatchComparison v-if="scan?.comparison" :comparison="scan.comparison"/>
  </section>
  <p v-if="data && !scan" class="empty">当前价格范围暂无观察记录。交易日开盘后扫描，或在计划任务中开启盘中发现。</p>
  <div v-if="scan" class="discovery">
    <section>
      <div class="search-row">
        <h2>观察名单</h2>
        <input v-model="query" type="search" aria-label="查找观察股" placeholder="查找股票代码或名称"/>
      </div>
      <div class="tabs">
        <button v-for="(group,label) in groups" :key="label" :aria-pressed="filter===label"
          @click="filter=String(label); focus=''">{{ label }} {{ group.length }}</button>
      </div>
      <DataList label="盘中观察" @page-rows="onPage" :items="visible" :fields="fields" :identify="r=>r.code" :reset="filter+query+scan.day">
        <template #股票="{row}">
          <button class="stock" :aria-pressed="row.code===stock?.code" @click="selectStock(row.code)">
            {{ row.initial.name }} <small>{{ row.code }}</small>
          </button>
        </template>
        <template #观察分="{row}">
          <b v-if="rating(row)" class="value">{{ rating(row)?.total.toFixed(1) }}</b>
          <span v-else :data-hint="row.rating && 'unavailable' in row.rating ? row.rating.unavailable : undefined">—</span>
        </template>
        <template #首次发现="{row}">{{ row.first.slice(11) }}</template>
        <template #现价="{row}">{{ row.current?.price.toFixed(2) ?? '—' }}</template>
        <template #涨幅="{row}"><b :class="tone(row.current?.change ?? null)">{{ percent(row.current?.change ?? null) }}</b></template>
      </DataList>
    </section>
    <section v-if="stock" ref="detail" class="detail">
      <h2>{{ stock.initial.name }} <small>{{ stock.code }}</small>
        <span v-if="scan.tracked_available">{{ stock.tracked?'昨日入选':'昨日名单外' }}</span>
      </h2>
      <p v-if="stock.current" class="price">
        <b :class="tone(stock.current.change)">{{ stock.current.price.toFixed(2) }}　{{ percent(stock.current.change) }}</b>
        快照 {{ stock.current.time }} · 最高涨幅 {{ percent(stock.current.peak) }}
      </p>
      <div class="reason" :class="{warning:stock.state!=='active'}">
        <strong>{{ labels[stock.state] }}</strong> · {{ reason(stock) }}
        <p v-if="limits">跌破 {{ limits.floor }} 元<span v-if="limits.ceiling">或高于 {{ limits.ceiling }} 元</span>时不再符合。日内最高价达到 {{ limits.peak }} 元，当天不再入选。</p>
      </div>
      <WatchScore :stock="stock" :count="scan.rated ?? 0"/>
      <p v-if="!stock.current" class="warning">以下分时截至首次快照。</p>
      <MinuteChart :day="scan.day" :code="stock.code" :scan="scan.id"/>
      <div class="track">
        <strong>首次发现 {{ stock.first.slice(11) }}</strong>
        <p>{{ stock.initial.time }} 报价 {{ stock.initial.price.toFixed(2) }} 元，高于开盘 {{ stock.initial.open.toFixed(2) }} 元，涨幅 {{ percent(stock.initial.change) }}，最高 {{ percent(stock.initial.peak) }}。</p>
        <p v-if="stock.follow">后续首笔有效快照 {{ stock.follow.time }} · {{ stock.follow.price.toFixed(2) }} 元，较首次
          <b :class="tone(stock.follow.change)">{{ percent(stock.follow.change) }}</b>，仅为价差。</p>
        <p v-else>暂无发现之后的新交易时段报价，未计算价差。</p>
      </div>
    </section>
  </div>
</template>
<style scoped>
.bar,.metrics,.tabs,.price { display:flex; align-items:center; gap:10px; flex-wrap:wrap; font-size:13px; color:var(--muted) }
.bar,.scope { margin-bottom:16px }
.bar a { color:var(--accent) }
.bar a:first-of-type { margin-left:auto }
select,input { background:var(--panel); padding:7px 10px; border:1px solid var(--border); border-radius:6px; color:var(--ink) }
.scope,.detail { padding:16px 18px; font-size:13px; color:var(--muted) }
.metrics { gap:8px 24px; margin-bottom:10px }
.metrics b { font-size:19px; color:var(--ink); margin-left:5px }
p { margin:5px 0 0 }
.discovery { display:grid; grid-template-columns:minmax(510px,1.12fr) minmax(390px,1fr); align-items:start; gap:16px }
.search-row { display:flex; align-items:center; justify-content:space-between; padding:14px 15px 0 }
.search-row input { width:172px; font-size:13px }
.value { color:var(--accent) }
.tabs { gap:3px; padding:10px }
.discovery :deep(td),.discovery :deep(th) { padding-inline:9px }
.tabs button { padding:6px 4px; border-radius:6px }
button[aria-pressed=true] { background:var(--soft); color:var(--accent); font-weight:600 }
.stock { border:0; display:inline-flex; gap:6px; padding:5px; margin-left:-5px }
small { color:var(--muted); font-weight:400; font-size:12px }
h2,.track strong { color:var(--ink) }
h2 span { margin-left:auto; color:var(--accent); font-size:12px }
.price b { font-size:19px }
.reason { background:var(--soft); color:var(--accent); margin:10px 0 15px; padding:9px 11px; border-radius:6px }
.reason p { color:var(--nav); font-size:12px }
.warning { color:var(--amber); background:var(--warm) }
.track { border-top:1px solid var(--grid); padding-top:12px; line-height:1.65 }
@media(max-width:1220px){
  .discovery { grid-template-columns:minmax(0,1fr) }
  .detail { grid-row:1 }
}
</style>
