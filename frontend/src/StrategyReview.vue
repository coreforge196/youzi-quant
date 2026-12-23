<script setup lang="ts">
/** 选择期和复核期分开显示，切换策略不改模拟委托。 */
import { computed, ref } from 'vue'
import DataList from '@/DataList.vue'
import { percent } from '@/market'
import type { AccountReport } from '@/WeeklyAccount.vue'

interface Period {
  total:number
  win:number|null
  closed:number
  drawdown:number
  without_best:number
}
interface Choice {
  key:string
  strategy:string
  normal:Period
  stress:Period
  points?:number
}
export interface Selection {
  start:string
  end:string
  early?:{strategy:string, stress:boolean, total:number, win:number|null, drawdown:number, closed:number}[]
  eligible:number
  focus:Choice|null
  audit:Choice[]
  picks:string[]
  window:{day:string, train:number, last_label:string}
}

const props=defineProps<{selection:Selection, report:AccountReport}>()
const focus=computed(()=>props.selection.focus)
const rows=computed(()=>props.report.results.filter(r=>r.strategy===focus.value?.strategy)
  .map(r=>({
    cost:r.stress?'压力费用':'标准费用',
    before:r.stress?focus.value!.stress:focus.value!.normal,
    review:r.yearly.find(y=>y.start.startsWith('2026')),
    account:r,
  })))
const audit=computed(()=>[...props.selection.audit].sort((a,b)=>(a.points??Infinity)-(b.points??Infinity)))
const leader=computed(()=>{
  const top=props.report.results.filter(r=>!r.stress).sort((a,b)=>b.total-a.total)[0]
  const group=props.selection.audit.find(r=>r.strategy===top?.strategy)
  return group && top.total>0 ? {...top,key:group.key} : null
})
const previous=computed(()=>props.selection.early?.filter(row=>!row.stress)??[])
const expanded=ref(false)
const rate=(n?:number|null)=>n==null?'—':n.toFixed(2)+'%'
</script>

<template>
  <section class="choice" aria-label="历史策略优选">
    <div class="bar">
      <h3>历史优选　{{ focus?.strategy??'暂无合格策略' }}</h3>
      <button :aria-expanded="expanded" @click="expanded=!expanded">{{ expanded?'收起筛选过程':'查看筛选过程' }}</button>
      <a v-if="focus" :href="'#models?model='+encodeURIComponent(focus.key)">查看对照账户</a>
    </div>
    <p>{{ selection.start }} 至 {{ selection.end }} 选出 {{ selection.eligible }} 组合格策略，按压力费用下的净收益与胜率等权排名。2026 年只复核，不重新排名。</p>
    <template v-if="focus">
      <div class="fee-comparison">
        <div v-for="row in rows" :key="row.cost" class="period">
          <strong>{{ row.cost }}</strong>
          <span>选择期净收益 <b>{{ percent(row.before.total) }}</b></span>
          <span>2026 年净收益 <b :class="{loss:(row.review?.total??0)<0}">{{ percent(row.review?.total??null) }}</b></span>
          <span>全程胜率 <b>{{ rate(row.account.win) }}</b></span>
          <span>累计净收益 <b>{{ percent(row.account.total) }}</b></span>
        </div>
      </div>
      <p>{{ selection.window.day }} 收盘信号　{{ selection.picks.join('、')||'无符合条件的股票' }}。仅作历史观察。</p>
    </template>
    <p v-if="leader && leader.key!==focus?.key">全程回看，标准费用下累计净收益最高的是
      <a :href="'#models?model='+encodeURIComponent(leader.key)">{{ leader.strategy }}</a>，净收益 {{ percent(leader.total) }}，胜率 {{ rate(leader.win) }}，最大回撤 {{ percent(leader.drawdown) }}。</p>
    <p v-if="previous.length" class="prior">2017～2023 年独立回放（标准费用）<span v-for="r in previous" :key="r.strategy">　{{ r.strategy }} <b>{{ percent(r.total) }}</b></span></p>
    <p v-else>本机缺少早期回放结果，暂无法判断跨时期表现。</p>
    <template v-if="expanded">
      <p>两种费用下都要净盈利、平仓至少 60 笔、回撤不超过 12%。压力费用下扣掉最大一笔盈利后仍要赚钱。同名额对照不参选。表内只列选择期数据，名次和越小越好。</p>
      <DataList label="选择期压力测试" :items="audit" :identify="r=>r.key" :reset="selection.end"
        :fields="{策略:r=>r.strategy,平仓:r=>r.stress.closed,净收益:r=>r.stress.total,胜率:r=>r.stress.win,最大回撤:r=>r.stress.drawdown,扣除最大盈利后余额变化:r=>r.stress.without_best,名次和:r=>r.points}">
        <template #净收益="{row}">{{ percent(row.stress.total) }}</template>
        <template #胜率="{row}">{{ rate(row.stress.win) }}</template>
        <template #最大回撤="{row}">{{ percent(row.stress.drawdown) }}</template>
        <template #扣除最大盈利后余额变化="{row}">{{ row.stress.without_best.toFixed(2) }} 元</template>
        <template #名次和="{row}">{{ row.points??(row.key.includes('matched')?'对照':'未通过') }}</template>
      </DataList>
    </template>
  </section>
</template>

<style scoped>
.choice { border-top:1px solid var(--border); padding:16px 0 4px }
.bar { display:flex; align-items:center; gap:14px; flex-wrap:wrap; margin:0 18px }
h3 { font-size:17px; margin:0 auto 0 0 }
p { color:var(--muted); font-size:13px; line-height:1.65; margin:10px 18px }
.fee-comparison { margin:12px 18px; border-left:3px solid var(--accent); background:var(--soft) }
.period { display:grid; grid-template-columns:1fr repeat(4,2fr); gap:10px; padding:10px 14px; font-size:13px }
.period + .period { border-top:1px solid var(--border) }
span { color:var(--muted) }
b { color:var(--ink); margin-left:6px; white-space:nowrap; font-variant-numeric:tabular-nums }
.bar button,.bar a { padding:6px 10px; border:1px solid var(--border); border-radius:7px; color:var(--accent) }
.prior span { display:inline-block }
.prior b,.loss { color:var(--amber) }
@media(max-width:1100px) { .period { grid-template-columns:repeat(2,1fr) } strong { grid-column:1/-1 } }
@media(max-width:620px) { .period b { display:block; margin:2px 0 } .prior span { display:block } .bar { gap:8px } h3 { width:100% } }
</style>
