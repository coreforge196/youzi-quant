<script setup lang="ts">
/** 使用归档入选值解释选股与排序，不根据后续走势重算。 */
import { ListChecks } from 'lucide-vue-next'
import PriceCost from '@/PriceCost.vue'
import { percent, type PricePlan, type PickRow } from '@/market'

/** 展示完整名单内的原始名次，搜索过滤不改变排名。 */
defineProps<{ stock: PickRow, count: number, plan?: PricePlan | null }>()
</script>

<template>
  <div class="reason">
    <div>
      <h2><ListChecks :size="17"/>为什么入选</h2>
      <span>原策略第 {{ stock.rank }} / {{ count }} 名</span>
    </div>
    <p>{{ stock.name }}在此前 5 个交易日有 {{ stock.count }} 次涨停，累计涨幅 <b>{{ percent(stock.prev) }}</b>，达到 8% 的强势门槛。选股日回落 <b>{{ Math.abs(stock.r).toFixed(2) }}%</b>，处于 1% 至 5% 的回调区间。含当日的 5 日平均成交额为 <b>{{ stock.avg.toFixed(2) }} 亿元</b>，达到 1 亿元门槛。</p>
    <PriceCost v-if="plan" :plan="plan" :price="stock.price"/>
    <p class="rank">核实涨停日　{{ stock.dates }}</p>
    <p class="rank">原策略按含当日的 5 日涨幅 <b>{{ percent(stock.r5) }}</b> 从高到低排名。涨幅相同，先排当日成交额较大的股票，再按代码升序。</p>
  </div>
</template>

<style scoped>
.reason { padding:14px 22px; border-bottom:1px solid var(--border); background:var(--tint) }
.reason > div { display:flex; align-items:center; justify-content:space-between; color:var(--accent) }
h2 { font-size:15px }
span { font-weight:600; font-size:13px }
p { margin-top:6px; font-size:13px; line-height:1.75 }
.rank { color:var(--muted) }
.rank b { color:var(--ink) }
@media(max-width:1220px) { .reason { padding-inline:15px } }
</style>
