<script setup lang="ts">
/** 首屏仅展示跨期筛选后的不同模型。详细对照默认收起。 */
import { computed, ref } from 'vue'
import DataList from '@/DataList.vue'
import { percent } from '@/market'

interface Trial {
  key:string
  strategy:string
  source:'probe'|'joint'|'flow'|'public'|null
  mode:'fixed'|'trailing'|'size'|'both'|'target5'|'target6'|null
  start:string
  end:string
  stress:boolean
  total:number
  annual:number
  profit:number
  win:number|null
  closed:number
  drawdown:number
  extended:number
  reduced:number
  enlarged:number
  hit_rate:number|null
  year_return?:number|null
  without_five?:number|null
  floor:number|null
  goal:number|null
}
export interface Shortlist {
  end:string
  cutoff:string
  total:number
  quarters:number
  weeks:number
  chosen:string[]
  results:Trial[]
  launch:Trial[]
}
const props=defineProps<{report:Shortlist}>()
const stress=ref(false)
const panel=ref<'launch'|'results'|'public'>('launch')
const periods=computed(()=>props.report.results.filter(r=>r.stress===stress.value))
const models=computed(()=>props.report.chosen.flatMap(key=>{
  const rows=periods.value.filter(r=>r.key===key)
  const early=rows.find(r=>r.start.startsWith('2017'))
  const recent=rows.find(r=>r.start.startsWith('2024'))
  return early && recent ? [{...recent,early}] : []
}))
const audit=computed(()=>{
  const rows=panel.value==='launch'
    ? props.report.launch.filter(r=>r.stress===stress.value)
    : periods.value.filter(r=>(r.source==='public')===(panel.value==='public'))
  return rows.filter(r=>r.start.startsWith('2024')).map(r=>({
    ...r,early:rows.find(e=>e.key===r.key && e.start.startsWith('2017'))?.total
  }))
})
function rate(value:number|null) {
  return value==null?'—':value.toFixed(2)+'%'
}
function exitRule(mode:Trial['mode']) {
  if(mode==='trailing'||mode==='both') return '按波动止损和跟踪止盈，第 4 日仍盈利至少 4% 可延至第 8 日。'
  if(mode==='target5'||mode==='target6') return '收盘浮盈超过 '+(mode==='target5'?5:6)+'% 或浮亏超过 3%，下一可卖开盘退出。'
  return '买入后第 5 个交易日收盘退出，停牌或跌停顺延。'
}
</script>

<template>
  <section class="shortlist" aria-label="历史模型对比">
    <div class="switches actions">
      <strong>历史观察 · {{ report.end }}</strong>
      <button :aria-pressed="!stress" @click="stress=false">标准费用</button>
      <button :aria-pressed="stress" @click="stress=true">压力费用</button>
    </div>
    <p>仅作历史回测，不自动下单。每段独立 4 万元，买入 / 卖出费率 {{ stress?'0.18% / 0.23%':'0.08% / 0.13%' }}。</p>
    <p v-if="!models.length">暂无通过全部条件的模型。</p>
    <article v-for="m in models" :key="m.key">
      <h3>{{ m.strategy }}</h3>
      <p>2024 年至 {{ m.end }} · 平仓 {{ m.closed }} 笔 · 净盈亏 {{ m.profit.toFixed(2) }} 元</p>
      <dl>
        <div><dt>累计净收益</dt><dd>{{ percent(m.total) }}</dd></div>
        <div><dt>年化收益</dt><dd>{{ percent(m.annual) }}</dd></div>
        <div><dt>交易胜率</dt><dd>{{ rate(m.win) }}</dd></div>
        <div><dt>最大回撤</dt><dd>{{ percent(m.drawdown) }}</dd></div>
      </dl>
      <p class="risk" v-if="m.year_return!=null && m.without_five!=null">
        {{ m.end.slice(0,4) }} 年至截止日 {{ percent(m.year_return) }}。近期累计净利润扣除盈利最大的五笔后剩 {{ m.without_five.toFixed(2) }} 元，仅用于衡量盈利集中度。
      </p>
      <details class="rules">
        <summary>交易规则与跨期表现</summary>
        <div class="rule"><b>入场</b><span>{{ m.source==='flow'?'临近压力且尚未突破，缩量与承接模型预估净收益超过 0.5%。':'放量突破后五日内首次回踩 EMA10，守住 EMA20，预估净收益超过 0.5% 且盈利方向分超过 0.5。' }}次日开盘价低于信号收盘价的 103% 才尝试买入，仅限 2～10 元主板非 ST 股。</span></div>
        <div class="rule"><b>仓位</b><span><template v-if="m.source==='probe'">先每天选一只，最近十笔已退出信号平均盈利后放宽至三只。</template><template v-if="m.mode==='size'||m.mode==='both'">主板上涨占比低于 40%、缺失或近五笔合计亏损时，单股预算降至 1/12。上涨占比至少 60% 且近五笔合计盈利时增至 1/4，其余为 1/6。本期低仓位 {{ m.reduced }} 笔，高仓位 {{ m.enlarged }} 笔。</template><template v-else>单股预算 1/6，最多三仓。</template></span></div>
        <div class="rule"><b>退出</b><span>{{ exitRule(m.mode) }}</span></div>
        <p>2017～2023 年净收益 {{ percent(m.early.total) }}，最大回撤 {{ percent(m.early.drawdown) }}。近期 {{ report.weeks }} 个强行情周中，连续五天每天达到 2% 的有 {{ m.floor }} 周，达到 5% 的有 {{ m.goal }} 周。</p>
      </details>
    </article>
    <details>
      <summary>查看筛选依据与未入选结果</summary>
      <p>两段在两档费用下均盈利且各平仓至少 60 笔，按较低的压力年化排序，同源只留一种。</p>
      <div class="switches actions">
        <button :aria-pressed="panel==='launch'" @click="panel='launch'">启动与龙头</button>
        <button :aria-pressed="panel==='results'" @click="panel='results'">退出与仓位</button>
        <button :aria-pressed="panel==='public'" @click="panel='public'">同花顺条件对照</button>
      </div>
      <p v-if="panel==='launch'">{{ report.total }} 次形态，按 {{ report.quarters }} 个季度训练。三日启动指收盘突破压力且较信号日涨至少 3%。无成交时胜率留空。</p>
      <p v-if="panel==='public'">社区策略的本地主板变体，截至 {{ report.cutoff }}。涨幅 3%～5%、换手率 3%～10%（均不含端点），MA5 高于 MA10。历史成分缺失，未复现原指数范围，不参与排名。</p>
      <p>早期为 2017～2023 年，其余指标均为 2024 年起。</p>
      <DataList label="短线规则对照" :items="audit" :identify="r=>r.key" :reset="panel+stress"
        :fields="{方案:r=>r.strategy,早期净收益:r=>r.early,近期净收益:r=>r.total,年化:r=>r.annual,胜率:r=>r.win,最大回撤:r=>r.drawdown,平仓:r=>r.closed,三日启动率:r=>r.hit_rate,延长持有:r=>r.extended}">
        <template #早期净收益="{row}">{{ percent(row.early??null) }}</template>
        <template #近期净收益="{row}">{{ percent(row.total) }}</template>
        <template #年化="{row}">{{ percent(row.annual) }}</template>
        <template #胜率="{row}">{{ rate(row.win) }}</template>
        <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
        <template #三日启动率="{row}">{{ rate(row.hit_rate) }}</template>
      </DataList>
    </details>
  </section>
</template>

<style scoped>
.shortlist { padding:16px 18px; border-top:1px solid var(--border) }
.switches.actions { display:flex; gap:8px; align-items:center; flex-wrap:wrap; padding:0 }
strong { margin-right:auto }
button[aria-pressed=true] { color:var(--accent); background:var(--soft) }
article { margin:16px 0; padding:16px 0 0; border-top:1px solid var(--border) }
.rules summary { color:var(--accent); background:transparent; padding:5px 0; font-weight:500 }
h3 { margin:0; font-size:17px }
dl { display:grid; grid-template-columns:repeat(4,1fr); padding:14px; gap:14px; background:var(--tint); border-radius:8px }
dt,p { color:var(--muted); line-height:1.7; font-size:13px }
dd { margin:5px 0 0; font-size:20px; font-weight:650; font-variant-numeric:tabular-nums }
.rule { display:flex; gap:16px; font-size:14px; line-height:1.75; margin:8px 0 }
.risk { color:var(--amber) }
.rule b { flex-shrink:0; color:var(--accent) }
summary { cursor:pointer; padding:12px; font-weight:600; font-size:14px }
@media(max-width:650px) {
  dl { grid-template-columns:repeat(2,1fr) }
  .shortlist { padding:12px }
  strong { width:100% }
}
</style>
