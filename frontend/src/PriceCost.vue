<script setup lang="ts">
/** 按信号日收盘价换算 100 股名义金额，未计费用。 */
import { computed } from 'vue'
import type { PricePlan } from '@/market'

/** 价格单位为元，使用整数分计算。 */
const props = defineProps<{ plan: PricePlan, price: number }>()
const amount = computed(() => Math.round(props.price * 100))
</script>

<template>
  <p>收盘价 {{ price.toFixed(2) }} 元，符合 {{ plan.min_fen/100 }}～{{ plan.max_fen/100 }} 元范围。
    100 股约 {{ amount.toLocaleString() }} 元，占本金 {{ (amount/plan.capital*100).toFixed(2) }}%（未计费用）。</p>
</template>

<style scoped>
p { font-size:13px; line-height:1.75; margin-top:6px }
</style>
