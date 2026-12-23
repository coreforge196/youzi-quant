<script setup lang="ts">
/** 按扫描时点读取题材、形态和复盘。模型训练报告有独立入口。 */
import { ArrowLeft, FlaskConical } from 'lucide-vue-next'
import SelectField from '@/SelectField.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { api, percent, tone, type Status } from '@/market'
import type { Breadth, StudyResponse } from '@/study'
import DataList from '@/DataList.vue'
import StudyShapes from '@/StudyShapes.vue'
import StudyTrials from '@/StudyTrials.vue'
import StudySummary from '@/StudySummary.vue'
import ModelReport from '@/ModelReport.vue'

const props=defineProps<{status:Status,running?:boolean}>()
defineEmits<{train:[]}>()
const query = new URLSearchParams(location.hash.split('?')[1])
const modelOpen = query.has('model')
const tabs=['主线题材','板块排名','启动形态','盘中回放','每日复盘']
const tab = ref(query.has('paper') ? '盘中回放' : '主线题材')
const day=ref('')
const round=ref(0)
const data=ref<StudyResponse>()
const error=ref('')
const loading=ref(true)
const report=computed(()=>data.value?.report)
const topics=computed(()=>tab.value==='主线题材')
const detail=ref<HTMLElement>()
async function selectBreadth(name:string){
  selected.value=selected.value===name?'':name
  await nextTick()
  detail.value?.scrollIntoView?.({block:'nearest'})
}
const selected=ref('')
watch([tab,()=>report.value?.id],()=>{selected.value=''})
const samples=computed(()=>{
  const group=breadth.value.find(row=>row.name===selected.value)
  const source=report.value?.market.samples
  return source && group?.codes ? group.codes.map(code=>source[code]).filter(Boolean) : []
})
const leading=computed(()=>report.value?.market.topics.filter(t=>t.leading)??[])
const breadth=computed(()=>topics.value ? report.value?.market.topics ?? [] : report.value?.market.sectors ?? [])
const recent=computed(()=>props.status.jobs.find(j=>['discovery','increment'].includes(j.kind) && j.state==='success')?.id)
const fields={
  名称:(r:Breadth)=>r.name, 判断:(r:Breadth)=>r.leading?'主线候选':r.strong?'强势':r.count<3?'小样本':'观察',
  样本:(r:Breadth)=>r.count, 上涨:(r:Breadth)=>r.up, 上涨占比:(r:Breadth)=>r.share,
  平均涨幅:(r:Breadth)=>r.mean, 仍符合:(r:Breadth)=>r.active
}
watch(day,()=>{ round.value=0 })
watch([day,round,recent],async(_,__,cleanup)=>{
  if (modelOpen) return
  let stale=false
  cleanup(()=>{stale=true})
  loading.value=true
  error.value=''
  const params=new URLSearchParams()
  if(day.value) params.set('day',day.value)
  if(round.value) params.set('scan_id',String(round.value))
  try {
    const next=await api<StudyResponse>('study?'+params)
    if(!stale) data.value=next
  }catch(e){ if(!stale) error.value=String(e) }
  finally { if(!stale) loading.value=false }
},{immediate:true})
</script>
<template>
  <div class="study">
    <div v-if="modelOpen" class="bar">
      <a class="research-link" href="#study"><ArrowLeft :size="15"/>返回综合复盘</a>
    </div>
    <div v-else class="bar">
      <SelectField>
        <select v-model="day" aria-label="复盘日期">
          <option value="">最近交易日</option>
          <option v-for="d in data?.days" :key="d">{{ d }}</option>
        </select>
      </SelectField>
      <SelectField>
        <select v-model="round" aria-label="复盘轮次">
          <option :value="0">最新一轮</option>
          <option v-for="r in data?.rounds" :key="r.id" :value="r.id">{{ r.observed.slice(11) }}</option>
        </select>
      </SelectField>
      <span v-if="report && !loading && !error">扫描完成于 {{ report.observed }}</span>
      <div class="destinations">
        <a href="#discovery">盘中记录</a>
        <a class="research-link" href="#study?model"><FlaskConical :size="15"/>模型训练与验证</a>
      </div>
    </div>
    <ModelReport v-if="modelOpen" :status="status" :running="!!running" @train="$emit('train')"/>
    <p v-else-if="error" role="alert" class="notice warn">{{ error }}</p>
    <p v-else-if="loading" class="empty">正在核对扫描记录…</p>
    <p v-else-if="!report" class="empty">该轮没有策略复盘记录。请选择新轮次或在盘中发现执行扫描。</p>
    <template v-else>
      <section class="stats">
        <div><small>行业覆盖 / 有效报价</small><strong>{{ report.market.covered }} / {{ report.valid }}</strong></div>
        <div><small>主线候选</small><strong>{{ leading.length }}</strong></div>
        <div><small>缩量形态</small><strong>{{ report.shapes.length }}</strong></div>
        <div><small>失效或待核验</small><strong>{{ report.failures.reduce((n,f)=>n+f.count,0) }}</strong></div>
      </section>
      <section>
        <div class="tabs" role="group" aria-label="盘中复盘内容">
          <button v-for="t in tabs" :key="t" :aria-pressed="tab===t" @click="tab=t">{{ t }}</button>
        </div>
        <template v-if="topics || tab==='板块排名'">
          <p class="hint">
            <b v-if="topics">主线候选 · {{ leading.map(r=>r.name).join('、') || '暂无' }}。</b>
            仅统计开盘前归档涨停池有行业记录的股票。按上涨占比、平均涨幅、样本数排序。至少 3 只、上涨占比 ≥ 60%、平均涨幅为正且有盘中观察股仍符合时标为强势。
            <template v-if="topics">主线候选另需近 7 日已收录的关联标题。关键词映射可重叠，仅作线索。</template>
          </p>
          <div v-if="samples.length" ref="detail" class="sample-detail">
            <div class="bar"><b>{{ selected }} · 本轮成分样本</b>
              <button class="why-button" @click="selected=''">收起</button>
            </div>
            <DataList label="成分样本" :items="samples" :reset="selected" :identify="r=>r.code"
              :fields="{股票:r=>r.name,代码:r=>r.code,行业:r=>r.sector,快照:r=>r.time,现价:r=>r.price,涨幅:r=>r.change,观察状态:r=>r.active?'仍符合':'未满足'}">
              <template #涨幅="{row}"><b :class="tone(row.change)">{{ percent(row.change) }}</b></template>
              <template #现价="{row}">{{ row.price.toFixed(2) }}</template>
            </DataList>
          </div>
          <DataList :key="tab" :label="tab" :items="breadth" :fields="fields" :identify="r=>r.name" :reset="report.id"
            action-label="关联行业与新闻依据" empty="没有可核验的行业样本">
            <template #名称="{row}">
              <button v-if="row.codes?.length" :aria-pressed="selected===row.name" @click="selectBreadth(row.name)">{{ row.name }}</button>
              <b v-else>{{ row.name }}</b>
            </template>
            <template #判断="{row}"><span :class="{lead:row.leading||row.strong}">{{ fields.判断(row) }}</span></template>
            <template #上涨占比="{row}">{{ (100*row.share).toFixed(1) }}%</template>
            <template #平均涨幅="{row}"><span :class="tone(row.mean)">{{ percent(row.mean) }}</span></template>
            <template v-if="topics" #actions="{row}">
              <div class="source">
                <span>{{ row.sectors?.join('、') }}</span>
                <a v-if="row.source" :href="row.source.link" target="_blank" rel="noopener noreferrer">
                  {{ row.news }} 条 · {{ row.source.title }} ↗
                </a>
                <small v-if="row.source">发布 {{ row.source.published.slice(0,16).replace('T',' ') }} · 首收 {{ row.source.first_seen.slice(0,16).replace('T',' ') }}</small>
                <small v-else>未匹配到已收录标题</small>
              </div>
            </template>
          </DataList>
        </template>
        <StudyShapes v-else-if="tab==='启动形态'" :key="report.id" :shapes="report.shapes" :prior="report.prior"/>
        <template v-else-if="tab==='盘中回放'">
          <StudyTrials v-if="report.trial" :key="report.id" :trial="report.trial"/>
          <p v-else class="empty">等待当天首次有评分的扫描，不补历史委托。</p>
        </template>
        <StudySummary v-else :key="report.id" :report="report" @save="report.brief=$event"/>
      </section>
    </template>
  </div>
</template>
<style scoped>
.study { display:grid; gap:16px; grid-template-columns:minmax(0,1fr) }
.bar,.tabs { display:flex; align-items:center; gap:10px; flex-wrap:wrap }
.bar,.hint,small,.source span { color:var(--muted); font-size:13px }
.sample-detail { margin:12px; border:1px solid var(--border); border-radius:8px; overflow:hidden }
.sample-detail .bar { padding:8px 12px; background:var(--soft); justify-content:space-between }
td button[aria-pressed=true] { background:var(--soft) }
.destinations,.research-link { display:inline-flex; align-items:center }
.destinations { margin-left:auto; gap:16px; flex-wrap:wrap }
.research-link { gap:6px; color:var(--nav); border:1px solid var(--border); padding:7px 11px; background:var(--panel); border-radius:7px }
.research-link:hover { color:var(--accent); border-color:var(--accent); text-decoration:none }
select { background:var(--panel); border:1px solid var(--border); border-radius:7px; padding:8px 10px; color:var(--ink) }
.stats { display:grid; grid-template-columns:repeat(4,1fr); gap:14px; padding:16px 20px }
.stats strong { display:block; font-size:21px; margin-top:4px }
.tabs { padding:12px 16px; border-bottom:1px solid var(--border); gap:5px }
.tabs button { border-radius:6px; color:var(--nav); padding:7px 12px }
.tabs button[aria-pressed=true],.lead { background:var(--soft); color:var(--accent); font-weight:600 }
.lead { border-radius:5px; padding:4px 7px }
.hint { line-height:1.8; margin:12px 18px }
.hint b { color:var(--ink) }
.source { display:grid; min-width:235px; max-width:390px; text-align:left; gap:4px; white-space:normal }
.source small { font-size:11px }
@media(max-width:760px){.destinations { margin-left:0 } .stats {grid-template-columns:repeat(2,1fr)} .tabs button {padding:6px 8px}}
</style>
