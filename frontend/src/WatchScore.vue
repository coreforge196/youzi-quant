<script setup lang="ts">
/** 明确区分昨日量能与分时量能。解释当轮排序，不向模拟账户传递信号。 */
import { computed } from 'vue'
import { percent } from '@/market'
import { rating, type Observation } from '@/discovery'

const props=defineProps<{stock:Observation, count:number}>()
const score=computed(()=>rating(props.stock))
const factors=computed(()=>{
  const v=score.value
  if(!v) return []
  return [
    {name:'短期趋势',value:v.parts.trend,detail:'昨收 '+props.stock.initial.previous.toFixed(2)+' · 5 日线 '+v.ma5.toFixed(3)+' · 10 日线 '+v.ma10.toFixed(3)},
    {name:'价格位置',value:v.parts.position,detail:'偏离昨日 5 日线 '+percent(v.deviation)},
    {name:'近期成交额',value:v.parts.liquidity,detail:'近 5 日平均 '+v.amount.toFixed(2)+' 亿元'},
    {name:'昨日量能',value:v.parts.volume,detail:'为此前 5 日均量的 '+v.volume.toFixed(2)+' 倍'},
    {name:'冲高回落',value:v.parts.retreat,detail:'距日内最高涨幅 '+v.retreat.toFixed(2)+' 个百分点'}
  ]
})
</script>
<template>
  <div v-if="score" class="score">
    <div class="heading">
      <strong>观察分 {{ score.total.toFixed(1) }}</strong>
      <span>第 {{ score.rank }} / {{ count }} 名</span>
      <small v-if="stock.anchor && stock.anchor.rank!==score.rank">首轮第 {{ stock.anchor.rank }} 名</small>
    </div>
    <p v-if="score.volume<1" class="note">昨日成交量低于此前五日均量，今天是否放量请核对下方同期数据。</p>
    <div v-for="part in factors" :key="part.name" class="factor">
      <span>{{ part.name }}</span>
      <progress :value="part.value" max="20" :aria-label="part.name"/>
      <b>{{ part.value.toFixed(1) }}</b>
      <span>{{ part.detail }}</span>
    </div>
    <details>
      <summary>评分规则与局限</summary>
      <p>五项各 20 分。昨收高于 5 日线、5 日线高于 10 日线各加 10 分。现价偏离 5 日线每 1% 扣 4 分。近 5 日均额达 2 亿元、昨日量达此前 5 日均量的 1.5 倍分别满分。日内回落 1.5 个百分点或更多为零分。其余按比例计算。</p>
      <p>同分先看回落小，再看均额高，最后按代码排序。分值仅用于安排查看顺序，未经收益验证。行业和下方分时数据不参与打分。</p>
    </details>
  </div>
  <p v-else-if="stock.rating && 'unavailable' in stock.rating" class="caution">{{ stock.rating.unavailable }}，未评分。</p>
  <p v-if="stock.industry" class="sector">历史行业 · {{ stock.industry.name }}（{{ stock.industry.day }} 涨停池）</p>
</template>
<style scoped>
.score { border-block:1px solid var(--grid); margin:10px 0 14px; padding:10px 0 }
.heading,.factor { display:flex; align-items:center; gap:10px; margin:4px 0 }
.heading { margin:0 0 8px; color:var(--ink) }
.heading strong { color:var(--accent); font-size:15px }
.heading small { margin-left:auto; color:var(--muted); font-size:12px }
.factor { display:grid; grid-template-columns:64px minmax(32px,16%) 32px 1fr; font-size:12px }
.factor span:first-child,.factor b { color:var(--ink) }
.factor b { text-align:right }
progress { display:block; border:none; width:100%; height:6px; border-radius:4px; overflow:hidden; background:var(--grid) }
progress::-webkit-progress-bar { background:var(--grid) }
progress::-webkit-progress-value { background:var(--accent); border-radius:4px }
details { font-size:12px; margin-top:7px }
summary { cursor:pointer; color:var(--accent); width:fit-content }
details p { margin:4px 0; line-height:1.7 }
.note { color:var(--amber); font-size:12px; margin:6px 0 }
.sector,.caution { margin:0 0 12px }
.caution { color:var(--amber) }
@media(max-width:550px) {
  .factor { gap:6px; grid-template-columns:60px 32px 28px 1fr }
  .heading { flex-wrap:wrap; font-size:12px }
}
</style>
