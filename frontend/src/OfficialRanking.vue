<script setup lang="ts">
/** 各工作区共用收盘排名。列表翻页、排序和查看行情都不能改变自动核验对象。 */
import { computed, ref, watch } from 'vue'
import { ChevronDown, RefreshCw } from 'lucide-vue-next'
import { loadCandidates, loadFlow, dailyStocks, officialStocks, type FlowSignal, type OfficialStock, type OfficialList } from '@/flow'
import { percent, tone, type Status } from '@/market'
import type { Account } from '@/paper'
import DailyPicks from '@/DailyPicks.vue'
import DataList from '@/DataList.vue'

const props=defineProps<{
  /** 已核验日及更新任务状态。 */
  status:Status
  /** 个人模拟账户只用于展示执行状态。 */
  account?:Account
}>()
const emit=defineEmits<{ranking:[list?:OfficialList]}>()
const open=ref(!!props.account)
const reload=ref(0)
const signal=ref<FlowSignal>()
const rows=ref<OfficialStock[]>([])
const error=ref('')
const loading=ref(false)
const lastUpdate=computed(()=>props.status.jobs.find(j=>j.kind==='increment' && j.state==='success')?.id)
const daily=computed(()=>!!signal.value?.daily?.length)
const first=computed(()=>rows.value[0])
const fields={
  排名:(r:OfficialStock)=>r.rank, 股票:(r:OfficialStock)=>r.name,
  收盘价:(r:OfficialStock)=>r.price, 涨跌幅:(r:OfficialStock)=>r.change,
  选股依据:(r:OfficialStock)=>r.reason, 模拟计划:(r:OfficialStock)=>r.rank
}
const plan=computed(()=>{
  const a=props.account
  if (!a) return ''
  if (!a.auto_intraday || a.intraday_trigger!=='flow') return '未绑定本计划'
  if (!props.status.discovery_enabled) return '计划已暂停'
  if (!signal.value?.accounts.includes(a.id)) return '账户绑定待核验'
  if (signal.value.day!==a.day) return '待同步账户'
  if (a.holdings.length || a.orders.some(o=>o.state==='pending')) return '持仓或委托占用，不加仓'
  return '仅核验第 1 名'
})
watch([reload,lastUpdate,()=>props.status.market_cutoff,()=>props.account],async(_,__,cleanup)=>{
  let cancelled=false
  cleanup(()=>{cancelled=true})
  emit("ranking")
  signal.value=undefined
  rows.value=[]
  error.value=''
  loading.value=true
  try {
    const data=await loadFlow()
    if (cancelled) return
    if (data.model!=='flow' || !data.ready || !data.day) throw new Error(data.reason||'等待核验收盘数据')
    if (data.strategy!=='fill') throw new Error('暂无逆势补位的核验日，请先更新日线')
    let ranked=data.ranking
    if (!ranked) {
      // 兼容尚未重启的本机后端，拒用不同日期的明细。
      const pool=await loadCandidates()
      if (cancelled) return
      if (!pool.ready || pool.day!==data.day || pool.omitted+pool.items.length!==data.candidates) {
        throw new Error('排名明细未同步，请刷新')
      }
      ranked=pool.items.filter(r=>r.state==='eligible')
    }
    const formal=officialStocks(data,ranked)
    const supplement=dailyStocks(data)
    rows.value=supplement.length ? supplement : formal
    signal.value=data
    emit("ranking",{day:data.day,items:rows.value,...(daily.value ? {daily:true} : {})})
  } catch(e) {
    if (!cancelled) error.value=e instanceof Error ? e.message : '排名暂不可用'
  } finally {
    if (!cancelled) loading.value=false
  }
},{immediate:true})
</script>
<template>
  <section class="official-ranking" :aria-label="daily?'每日推荐':'逆势补位正式排名'" :aria-busy="loading">
    <div class="ranking-head">
      <a href="#screener"><strong>{{ daily?'每日推荐':'逆势补位' }}</strong></a>
      <span v-if="loading">正在核对排名…</span>
      <span v-else-if="error" role="status">{{ error }}</span>
      <template v-else-if="signal">
        <time>{{ signal.day }} 收盘</time>
        <template v-if="first">
          <a :href="'#quotes?code='+first.code+'&day='+signal.day">第 1 名　{{ first.name }} {{ first.code }}</a>
          <span v-if="first.setup">{{ first.setup }}</span>
          <span v-if="daily">仅观察 · 不自动买入</span>
          <span v-else-if="account">{{ plan }} · 不递补</span>
          <button :aria-expanded="open" @click="open=!open">{{ open?'收起排名':'查看排名' }} · {{ rows.length }} 只 <ChevronDown :size="14"/></button>
        </template>
        <template v-else>
          <strong>{{ signal.daily_reason || '无入选' }}</strong>
          <span v-if="account">{{ signal.reason }}，不自动买入</span>
        </template>
      </template>
      <button class="reload" :disabled="loading" aria-label="刷新正式排名" @click="reload++"><RefreshCw :size="14"/></button>
    </div>
    <DailyPicks v-if="open && daily && signal?.day" :day="signal.day" :rows="rows"/>
    <DataList v-else-if="open && first && signal" mobile-sort label="正式入选排名" :fields="fields"
      :items="rows" :identify="r=>r.code" :reset="signal.day??''">
      <template #排名="{row}"><b>{{ row.rank }}</b></template>
      <template #股票="{row}"><a :href="'#quotes?code='+row.code+'&day='+signal.day">{{ row.name }} {{ row.code }}</a></template>
      <template #收盘价="{row}">{{ row.price.toFixed(2) }}</template>
      <template #涨跌幅="{row}"><span :class="tone(row.change)">{{ percent(row.change*100) }}</span></template>
      <template #选股依据="{row}"><div class="reason"><div v-if="row.setup">{{ row.setup }}</div>{{ row.reason }}</div></template>
      <template #模拟计划="{row}"><b v-if="row.rank===1" class="primary-rank">首名核验</b><template v-else>仅展示</template></template>
    </DataList>
  </section>
</template>
<style scoped>
.official-ranking { min-width:0; margin-bottom:14px }
.ranking-head { display:flex; align-items:center; flex-wrap:wrap; gap:8px 16px; padding:10px 16px; font-size:13px }
time,.ranking-head span { color:var(--muted) }
.ranking-head button { gap:4px; font-size:13px; min-height:30px; padding:5px 9px }
button[aria-expanded=true] svg { transform:rotate(180deg) }
.reload { margin-left:auto }
.primary-rank { color:var(--accent) }
@media(max-width:760px) {
  .official-ranking :deep(thead) { display:none }
  .official-ranking :deep(tr) { display:grid; grid-template-columns:auto 1fr auto; padding:10px; border-top:1px solid var(--border) }
  .official-ranking :deep(td) { padding:4px; text-align:left; border:0; white-space:normal }
  .official-ranking :deep(td[data-field="选股依据"]) { grid-column:1/-1; grid-row:3 }
  .official-ranking :deep(td[data-field="模拟计划"]) { grid-row:2; grid-column:2/4; text-align:right }
}
.reason { white-space:normal; min-width:195px; line-height:1.6 }
</style>
