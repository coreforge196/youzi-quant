<script setup lang="ts">
/** 候选股收盘轨迹。各行独立缩放，红绿表示首尾收盘价方向。 */
import { computed } from 'vue'
import { percent, tone } from '@/market'

/** 已按日期升序排列的最近有效收盘价，单位为元。 */
const props = defineProps<{ prices?: number[] }>()
const curve = computed(() => {
  const values = props.prices
  if (!values || values.length < 2 || values.some(v => !Number.isFinite(v) || v <= 0)) return
  const min = Math.min(...values)
  const range = Math.max(...values) - min
  const delta = (values.at(-1)! / values[0] - 1) * 100
  const points = values.map((v, i) => {
    const x = 2 + i * 72 / (values.length - 1)
    const y = range ? 26 - (v - min) / range * 22 : 15
    return [x, y]
  })
  return {
    color: tone(delta), points: points.join(' '), end: points.at(-1)![1],
    label: '最近 ' + values.length + ' 个有成交日，首尾收盘价变化 ' + percent(delta)
  }
})
</script>

<template>
  <svg v-if="curve" class="trend" viewBox="0 0 77 30" :class="curve.color" role="img" :aria-label="curve.label">
    <title>{{ curve.label }}</title>
    <polygon :points="'2,29 ' + curve.points + ' 74,29'" fill="currentColor" fill-opacity=".075"/>
    <polyline :points="curve.points" fill="none" stroke="currentColor" stroke-width="1.7"
      stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>
    <circle cx="74" :cy="curve.end" r="2.1" fill="currentColor"/>
  </svg>
  <span v-else class="no-trend" data-hint="可用行情不足">—</span>
</template>

<style scoped>
.trend { display:block; width:100%; max-height:33px }
.no-trend { text-align:center; color:var(--muted) }
</style>
