<script setup lang="ts">
/** 分时名单只展示当时快照，晚间按同日正式归档对照。 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import { api, jobNames, percent, stageTimes, tone, type Selection, type StageKind, type Status } from '@/market'
import { useIndustry } from '@/industry'
import IndustryFilter from '@/IndustryFilter.vue'
import IndustryEvidence from '@/IndustryEvidence.vue'
import DataList from '@/DataList.vue'
import DateField from '@/DateField.vue'
import { logLink } from '@/logLink'

interface Row {
  code:string
  name:string
  price:number
  time:string
  change:number
  trigger?:number
  support?:number
  ratio?:number
  gap?:number
  prev?:number
  avg?:number
}
interface Snapshot {
  industry?:import('@/industry').IndustrySnapshot
  observed:string
  prior:string
  valid:number
  total:number
  watch:Row[]
  pullbacks:Row[]
}
interface Result {
  today:string
  day:string
  clock:string
  band:number[]
  results:Partial<Record<StageKind,Snapshot>>
}
const props=defineProps<{status:Status,records:Selection[]}>()
const keys=Object.keys(stageTimes) as StageKind[]
const data=ref<Result>()
const day=ref('')
const selected=ref<StageKind>()
const group=ref<'watch'|'pullbacks'>('watch')
const query=ref('')
const error=ref('')
const loading=ref(false)
const current=computed(()=>selected.value ?? keys.filter(k=>data.value?.results[k]).at(-1)
  ?? keys.filter(k=>stageTimes[k]<=(data.value?.clock ?? '')).at(-1) ?? 'auction')
const result=computed(()=>data.value?.results[current.value])
const isClose=computed(()=>current.value==='preview' || current.value==='recheck')
const activeGroup=computed(()=>isClose.value?group.value:'watch')
const entries=computed(()=>result.value?.[activeGroup.value] ?? [])
const industry=useIndustry(()=>result.value?.observed, ()=>entries.value, ()=>result.value?.industry)
const rows=computed(()=>industry.rankCandidates(entries.value.filter(r=>
  industry.matches(r.code) && (r.name+r.code).includes(query.value.trim()))))
const official=computed(()=>props.records.find(r=>r.date===data.value?.day && r.id!=='example'))
const compare=computed(()=>{
  const base=data.value?.results.preview
  if (!base || current.value!=='recheck' || !result.value) return
  const before=new Set(base[activeGroup.value].map(r=>r.code))
  const after=new Set(entries.value.map(r=>r.code))
  return {before,removed:base[activeGroup.value].filter(r=>!after.has(r.code)),added:entries.value.filter(r=>!before.has(r.code))}
})
const officialCodes=computed(()=>new Set(official.value?.picks.map(p=>p.code)))
const onlyOfficial=computed(()=>{
  if (!official.value || activeGroup.value!=='pullbacks') return []
  const codes=new Set(entries.value.map(r=>r.code))
  return official.value.picks.filter(r=>!codes.has(r.code))
})
const fields=computed(()=>{
  const list:Record<string,(r:Row)=>string|number|undefined>={
    原排名:r=>entries.value.indexOf(r)+1, 股票:r=>r.code, 行业与题材:r=>industry.find(r.code)?.label, 快照价:r=>r.price, 涨跌幅:r=>r.change
  }
  if (current.value==='auction') list.开盘涨幅=r=>r.gap
  else {
    list.突破观察价=r=>r.trigger
    list.支撑=r=>r.support
    if (activeGroup.value==='watch') list.缩量幅度=r=>r.ratio==null?undefined:1-r.ratio
    else {
      list.此前五日涨幅=r=>r.prev
      list.五日均额=r=>r.avg
      if (official.value) list.正式名单=r=>officialCodes.value.has(r.code)?'已入选':'未入选'
    }
  }
  if(compare.value) list.较初选=r=>compare.value?.before.has(r.code)?'保留':'新增'
  list.报价时间=r=>r.time
  return list
})
const lastJob=computed(()=>props.status.jobs.find(j=>j.kind===current.value && j.started.startsWith(data.value?.day ?? '')))
const hint=computed(()=>{
  if (lastJob.value?.state==='running') return '正在核对报价，完成后自动显示名单。'
  if (lastJob.value?.state==='failed') return lastJob.value.message
  if (data.value?.day!==data.value?.today) return '该日期没有保存这一阶段的快照。'
  if (props.status.schedule?.enabled===false || props.status.stages?.[current.value]===false) return '任务已关闭，可在计划任务中开启。'
  if ((data.value?.clock ?? '')<stageTimes[current.value]) return '等待交易日 '+stageTimes[current.value]+' 执行。'
  return '暂无本阶段的有效快照。错过时段不会用后续报价补写。'
})
function pick(key:StageKind) {
  selected.value=key
  if (location.hash.includes('stage=')) window.history.replaceState(null,'','#screener?strategy=stages&stage='+key)
  group.value='watch'
  query.value=''
}
function readHash(){
  const key=new URLSearchParams(location.hash.split('?')[1]).get('stage')
  selected.value=keys.find(k=>k===key)
}
let request=0
async function refresh() {
  const id=++request
  loading.value=true
  try {
    const value=await api<Result>('stages'+(day.value?'?day='+day.value:''))
    if(id!==request) return
    data.value=value
    error.value=''
  } catch(e) {
    if (id===request) {error.value=String(e);data.value=undefined}
  } finally { if(id===request) loading.value=false }
}
readHash()
window.addEventListener('hashchange',readHash)
watch([day,()=>props.status.last_check,()=>props.status.jobs[0]?.state,()=>props.status.plan?.min_fen,()=>props.status.plan?.max_fen],
()=>{void refresh()},{immediate:true})
onBeforeUnmount(()=>{request++;window.removeEventListener('hashchange',readHash)})
</script>

<template>
  <section class="stages">
    <div class="bar actions">
      <h2>分时选股</h2>
      <DateField aria-label="快照日期" :model-value="day || data?.today || ''" :max="data?.today"
        @update:model-value="day=$event===data?.today?'':$event;data=undefined;query=''"/>
      <button :disabled="loading" @click="refresh"><RefreshCw :size="15"/>刷新</button>
      <a href="#researchTasks">研究任务</a>
    </div>
    <div class="steps" role="group" aria-label="选股时段">
      <button v-for="key in keys" :key="key" :aria-pressed="current===key" @click="pick(key)">
        <strong>{{ stageTimes[key] }}</strong>{{ jobNames[key] }}
      </button>
      <a href="#screener?strategy=close"><strong>{{ status.schedule?.run_time || '18:30' }}</strong>正式归档</a>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="!data">读取分时选股…</p>
    <template v-else-if="result">
      <div class="meta">
        <strong>{{ result.observed }} 采集</strong>
        <span>有效报价 {{ result.valid }} / {{ result.total }}</span>
        <span>价格范围 {{ data.band.join('～') }} 元</span>
        <a :href="logLink(current)">执行日志</a>
      </div>
      <div class="bar options">
        <div v-if="isClose" class="periods">
          <button :aria-pressed="group==='watch'" @click="group='watch';query=''">启动前观察 {{ result.watch.length }}</button>
          <button :aria-pressed="group==='pullbacks'" @click="group='pullbacks';query=''">强势回调 {{ result.pullbacks.length }}</button>
        </div>
        <h2 v-else>{{ jobNames[current] }} · {{ entries.length }} 只</h2>
        <input type="search" placeholder="搜索名称或代码" aria-label="搜索分时名单" v-model="query"/>
      </div>
      <p v-if="current==='auction'">竞价后有成交的公开快照，开盘涨幅 1% 至不足 3%。不含逐笔竞价。</p>
      <p v-else-if="activeGroup==='watch'">依据 {{ result.prior }} 及以前的日线找缩量、接近前高且未突破的股票。{{ isClose?'按快照更新次日五日支撑和突破观察价。':'原排名按距五日突破价从近到远排列。' }}</p>
      <p v-else>按前五日涨停估算，前五日涨幅至少 8%，当日回调 1%～5%，五日日均成交额至少 1 亿元。以晚间正式归档为准。</p>
      <p v-if="isClose"><b>{{ official?'已归档，快照保留原值':'快照待核验' }}</b> · 仅供观察，不触发模拟下单。<span v-if="current==='recheck' && !compare">未取得同日初选，无法比较增减。</span></p>
      <p v-if="compare">较初选新增 {{ compare.added.length }} 只，移出 {{ compare.removed.length }} 只。</p>
      <IndustryFilter :model="industry"/>
      <DataList mobile-sort :key="current+activeGroup" label="分时名单" :items="rows" :identify="r=>r.code" :fields="fields"
        :reset="query+industry.recommended+result.observed+industry.sector+industry.topic+industry.strong" empty="没有符合条件的股票">
        <template #股票="{row}"><strong>{{ row.name }}</strong>　{{ row.code }}</template>
        <template #行业与题材="{row}">
          <details v-if="industry.find(row.code)" class="sector-row">
            <summary>{{ industry.find(row.code)?.label }} {{ industry.find(row.code)?.stats?.strong?' · 强势':'' }}</summary>
            <IndustryEvidence :model="industry" :code="row.code"/>
          </details>
          <span v-else>—</span>
        </template>
        <template #快照价="{row}">{{ row.price.toFixed(2) }}</template>
        <template #涨跌幅="{row}"><b :class="tone(row.change)">{{ percent(row.change) }}</b></template>
        <template #开盘涨幅="{row}">{{ percent(row.gap ?? null) }}</template>
        <template #突破观察价="{row}">{{ row.trigger?.toFixed(2) }}</template>
        <template #支撑="{row}">{{ row.support?.toFixed(2) }}</template>
        <template #缩量幅度="{row}">{{ ((1-(row.ratio??1))*100).toFixed(1) }}%</template>
        <template #此前五日涨幅="{row}">{{ percent(row.prev ?? null) }}</template>
        <template #五日均额="{row}">{{ row.avg?.toFixed(2) }} 亿</template>
      </DataList>
      <details v-if="onlyOfficial.length">
        <summary>正式归档新增 · {{ onlyOfficial.length }} 只</summary>
        <DataList mobile-sort label="归档新增" :items="onlyOfficial" :identify="r=>r.code"
          :fields="{股票:r=>r.name,代码:r=>r.code,收盘价:r=>r.price}"/>
      </details>
      <details v-if="compare?.removed.length">
        <summary>已移出名单 · {{ compare.removed.length }} 只</summary>
        <DataList mobile-sort label="移出名单" :items="compare.removed" :identify="r=>r.code"
          :fields="{股票:r=>r.name,代码:r=>r.code,初选价:r=>r.price}"/>
      </details>
    </template>
    <p v-else>{{ hint }}　<a :href="logLink(current)">执行日志</a></p>
  </section>
</template>

<style scoped>
.sector-row { margin:0; padding:0; max-width:350px; white-space:normal }
.sector-row summary { color:var(--accent); cursor:pointer }
.bar,.meta,.steps { display:flex; align-items:center; flex-wrap:wrap; gap:10px 16px; padding:16px 20px }
.bar h2 { margin-right:auto }
.bar button { padding:7px 12px }
.bar :deep(.date-input),input { height:36px; padding:0 10px; border-radius:7px; border:1px solid var(--border); max-width:100% }
.steps { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:6px; padding-block:0 12px }
.steps button,.steps a { display:flex; align-items:center; justify-content:center; gap:8px; flex-wrap:wrap; color:var(--nav); background:var(--tint); border-radius:7px; padding:10px }
.steps button[aria-pressed=true],.steps button:hover,.steps a:hover { background:var(--soft); color:var(--accent) }
.meta { color:var(--muted); font-size:13px; border-block:1px solid var(--border); padding-block:12px }
.meta strong { color:var(--ink) }
.meta a,.options input { margin-left:auto }
.options { padding-bottom:2px }
p { padding:4px 20px 12px; color:var(--muted); font-size:13px; line-height:1.65 }
p b { color:var(--amber) }
.steps + p { padding-block:18px }
@media(max-width:600px){
  .stages :deep(.table-wrap table) { width:100%; min-width:0 }
  .stages :deep(thead) { display:none }
  .stages :deep(tbody tr) { display:grid; grid-template-columns:1fr 1fr; padding:10px; border-top:1px solid var(--border) }
  .stages :deep(tbody td) { padding:4px; text-align:left; border:0; white-space:normal }
  .stages :deep(tbody td:first-child) { grid-column:1/-1 }
  .stages :deep(tbody td:not(:first-child)::before) { content:attr(data-field); color:var(--muted); padding-right:6px }
}
@media(max-width:780px){
  .steps { grid-template-columns:repeat(auto-fit,minmax(91px,1fr)) }
  .steps button,.steps a { gap:2px; flex-direction:column; padding:6px; font-size:13px }
  .bar,.steps,.meta,p { padding-inline:12px }
  .options input { width:100% }
  .options .periods { flex-wrap:wrap }
}
</style>
