<script setup lang="ts">
/** 按首轮冻结的独立组合比较。成交、拒单、延期及未到期分别列示。 */
import { computed, ref } from 'vue'
import { money } from '@/paper'
import { api, percent, tone } from '@/market'
import DataList from '@/DataList.vue'
import type { Trial } from '@/study'

const props=defineProps<{trial:Trial}>()
interface History {
  name:string
  days:number
  empty:number
  orders:number
  filled:number
  closed:number
  completed:number
  win_rate:number|null
  payoff:number|null
  mean:number|null
}
const history=ref<History[]>()
const loading=ref(false)
const error=ref('')
async function compare(){
  if(history.value){history.value=undefined;return}
  loading.value=true
  error.value=''
  try{ history.value=await api<History[]>('study/performance') }
  catch(e){error.value=String(e)}
  finally{loading.value=false}
}
const group=ref('')
const orders=computed(()=>props.trial.groups.filter(g=>!group.value || g.name===group.value)
  .flatMap(g=>g.orders.map(o=>({...o,group:g.name}))))
</script>
<template>
  <p class="hint">{{ trial.start }} 冻结名单。每组独立回放 {{ money(trial.capital) }} 元，不影响个人模拟盘。</p>
  <div class="portfolios">
    <button v-for="g in trial.groups" :key="g.name" :aria-pressed="group===g.name"
      @click="group=group===g.name?'':g.name">
      <strong>{{ g.name }} <span>{{ g.filled }} / {{ g.orders.length }} 笔成交</span></strong>
      <b>{{ money(g.equity) }} <span :class="tone(g.change)">{{ g.filled?percent(g.change):'—' }}</span></b>
      <span>净变化 {{ money(g.equity-trial.capital) }} 元 · 费用 {{ money(g.fees) }} 元</span>
    </button>
  </div>
  <p class="hint">点击组合筛选明细，再点取消。持仓按最新有效报价或核验收盘估值。{{ trial.replay?'指定轮次只显示当时状态，不计入其后的估值与退出。':'选择最新一轮可查看后续日线核验后的退出结果。' }}</p>
  <DataList label="模拟验证" :items="orders" :reset="group" :identify="r=>r.group+r.code" empty="本组没有满足条件的样本"
    :fields="{组合:r=>r.group,股票:r=>r.name,信号价:r=>r.signal,限价:r=>r.limit,状态:r=>r.state,模拟买入:r=>r.entry,估值或退出:r=>r.exit??r.mark,净变化:r=>r.pnl,依据:r=>r.reason}">
    <template #股票="{row}">{{ row.name }} {{ row.code }}</template>
    <template #信号价="{row}">{{ money(row.signal) }}</template>
    <template #限价="{row}">{{ money(row.limit) }}</template>
    <template #模拟买入="{row}">{{ money(row.entry) }} <small>{{ row.entry_time }}</small></template>
    <template #估值或退出="{row}">{{ row.entry?money(row.exit??row.mark):'—' }} <small>{{ row.exit_day||row.mark_day||row.quote_time }}</small></template>
    <template #净变化="{row}"><b :class="tone(row.pnl??null)">{{ money(row.pnl) }}</b></template>
    <template #依据="{row}"><div class="why">{{ row.reason }}
      <small v-if="row.delays">{{ row.delays.map(d=>d.day+' '+d.reason).join('、') }}</small>
    </div></template>
  </DataList>
  <div class="history" v-if="!trial.replay">
    <button class="why-button" :disabled="loading" @click="compare">{{ loading?'正在核验…':history?'收起跨日统计':'查看跨日统计' }}</button>
    <p v-if="error" role="alert" class="notice warn">{{ error }}</p>
    <template v-if="history">
      <p class="hint">统计当前价格范围内所有采样日，每天仅取最后一轮。胜率和盈亏比只统计已退出委托，平均变化只统计有成交且全部退出的独立组。空值表示样本不足。</p>
      <DataList label="跨日统计" :items="history" :identify="r=>r.name"
        :fields="{组合:r=>r.name,采样日:r=>r.days,空组日:r=>r.empty,委托:r=>r.orders,成交:r=>r.filled,退出:r=>r.closed,胜率:r=>r.win_rate,盈亏比:r=>r.payoff,结清日:r=>r.completed,平均变化:r=>r.mean}">
        <template #胜率="{row}">{{ percent(row.win_rate) }}</template>
        <template #盈亏比="{row}">{{ row.payoff?.toFixed(2)??'—' }}</template>
        <template #平均变化="{row}">{{ percent(row.mean) }}</template>
      </DataList>
    </template>
  </div>
  <details>
    <summary>回放规则与成本</summary>
    <p class="hint">每股 100 股，按代码升序选前三作对照，各组允许包含同一股票。首轮后 10 个交易分钟内，只尝试首个累计量增加的有效快照。模拟买入加 0.01 元，限价不高于信号价上浮 1% 及个人上限。后续交易日开盘减 0.01 元尝试退出，受限时顺延。买入费率 0.08%，卖出 0.13%。快照不能证明可成交，组合按日重置。</p>
  </details>
</template>
<style scoped>
.history button,details { margin:12px 18px }
.portfolios { display:grid; grid-template-columns:repeat(auto-fit,minmax(225px,1fr)); gap:12px; margin:14px 18px }
.portfolios button { display:grid; justify-content:stretch; text-align:left; padding:14px; gap:10px; background:var(--tint); border:1px solid var(--border); border-radius:8px }
.portfolios button[aria-pressed=true] { background:var(--soft); border-color:var(--accent) }
.portfolios b { font-size:21px }
.portfolios span { font-size:13px; font-weight:500 }
.portfolios strong span,.portfolios b span { float:right }
.portfolios strong span,button>span,small { color:var(--muted) }
small { display:block }
.why { min-width:155px; max-width:250px; white-space:normal }
.hint { margin:12px 18px; font-size:13px; color:var(--muted); line-height:1.7 }
</style>
