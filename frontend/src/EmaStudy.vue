<script setup lang="ts">
/** 将两段回放并列，切换费用不重新选组。 */
import { computed, ref } from 'vue'
import DataList from '@/DataList.vue'
import { percent } from '@/market'

interface Trial {
  key:string
  strategy:string
  stress:boolean
  start:string
  end:string
  total:number
  annual:number
  drawdown:number
  closed:number
  fees:number
  win:number|null
  floor:number|null
  goal:number|null
}
export interface EmaReport {
  end:string
  total:number
  folds:number
  weeks:number
  results:Trial[]
}
const props=defineProps<{report:EmaReport}>()
const stress=ref(false)
const groups=computed(()=>{
  const rows=props.report.results.filter(r=>r.stress===stress.value)
  return rows.filter(r=>r.start.startsWith('2024')).map(r=>({
    ...r, early:rows.find(e=>e.key===r.key && e.start.startsWith('2017'))
  }))
})
</script>

<template>
  <section class="ema-study">
    <div class="actions">
      <h3>放量突破后首次回踩均线</h3>
      <button :aria-pressed="!stress" @click="stress=false">标准费用</button>
      <button :aria-pressed="stress" @click="stress=true">压力费用</button>
    </div>
    <p>独立实验截至 {{ report.end }}，共 {{ report.total.toLocaleString('zh-CN') }} 次形态，按 {{ report.folds }} 个季度验证。每段从 4 万元开始，次日开盘尝试买入，买入后第 5 个交易日计划退出。不生成模拟委托。</p>
    <p>早期为 2017～2023 年，后期为 2024 年至实验截止日。除早期净收益外各列均对应后期。强行情共 {{ report.weeks }} 周，逐日达标要求同一周五天全部达到门槛。</p>
    <DataList label="首次回踩对照" :items="groups" :identify="r=>r.key" :reset="Number(stress)"
      :fields="{方案:r=>r.strategy,早期净收益:r=>r.early?.total,后期净收益:r=>r.total,年化:r=>r.annual,胜率:r=>r.win,平仓:r=>r.closed,最大回撤:r=>r.drawdown,费用:r=>r.fees,'每天≥2%周数':r=>r.floor,'每天≥5%周数':r=>r.goal}">
      <template #早期净收益="{row}">{{ percent(row.early?.total??null) }}</template>
      <template #后期净收益="{row}">{{ percent(row.total) }}</template>
      <template #年化="{row}">{{ percent(row.annual) }}</template>
      <template #胜率="{row}">{{ row.win==null?'—':row.win.toFixed(2)+'%' }}</template>
      <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
      <template #费用="{row}">{{ row.fees.toFixed(2) }} 元</template>
    </DataList>
    <details>
      <summary>交易条件和费用</summary>
      <p>买入 / 卖出费率为 {{ stress ? '0.18% / 0.23%' : '0.08% / 0.13%' }}。只研究 2～10 元主板非 ST 股，每股预算为账户净值的六分之一，最多持有 3 只。</p>
      <p>要求突破后五天内首次回踩 EMA10 且收盘守住 EMA20。回归组按预测扣费收益排序，联合组还要求盈利方向分超过 0.5。试仓组先每天只选一只，最近十笔已退出信号平均盈利后才放宽至三只。</p>
    </details>
  </section>
</template>

<style scoped>
.ema-study { border-top:1px solid var(--border); padding-bottom:12px }
.actions { display:flex; gap:10px; align-items:center; flex-wrap:wrap; padding:16px 18px 6px }
h3 { margin:0 auto 0 0; font-size:16px }
button[aria-pressed=true] { color:var(--accent); background:var(--soft) }
p { margin:10px 18px; line-height:1.7; color:var(--muted); font-size:13px }
details { margin:12px 18px }
details p { margin-inline:0 }
@media (max-width: 540px) {
  .actions h3 { width:100% }
  .actions button { flex:1 }
}
</style>
