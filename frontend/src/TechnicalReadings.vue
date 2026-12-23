<script setup lang="ts">
/** 收盘技术指标与模型评分分开展示，短窗口只隐藏尚不能计算的项目。 */
import type { Technical } from '@/useOutlook'
import { tone } from '@/market'

defineProps<{ values:Technical }>()
function format(value?:number, digits=2, signed=false) {
  if (value == null || !Number.isFinite(value)) return '—'
  return (signed && value > 0 ? '+' : '') + value.toFixed(digits)
}
</script>

<template>
  <div class="readings">
    <div class="heading"><b>MACD (12, 26, 9)</b>
      <span v-if="values.macd_delta!=null">柱变化 <strong :class="tone(values.macd_delta)">{{ format(values.macd_delta,4,true) }}</strong></span>
      <span v-else-if="values.macd==null">需 34 根日线</span>
    </div>
    <dl>
      <div><dt>DIF</dt><dd>{{ format(values.dif,4) }}</dd></div>
      <div><dt>DEA</dt><dd>{{ format(values.dea,4) }}</dd></div>
      <div><dt>MACD 柱</dt><dd :class="tone(values.macd ?? null)">{{ format(values.macd,4) }}</dd></div>
    </dl>
    <div class="heading"><b>KDJ (9, 3, 3)</b>
      <span v-if="values.j_delta!=null">J 变化 <strong :class="tone(values.j_delta)">{{ format(values.j_delta,2,true) }}</strong></span>
      <span v-else-if="values.k==null">需 9 根日线</span>
    </div>
    <dl>
      <div><dt>K</dt><dd>{{ format(values.k) }}</dd></div>
      <div><dt>D</dt><dd>{{ format(values.d) }}</dd></div>
      <div><dt>J</dt><dd>{{ format(values.j) }}</dd></div>
    </dl>
    <template v-if="values.length!=null">
      <div class="heading"><b>RSI (6, 12, 24)</b><span>连续 {{ values.length }} 根日线</span></div>
      <dl>
        <div><dt>RSI6</dt><dd>{{ format(values.rsi6) }}</dd></div>
        <div><dt>RSI12</dt><dd>{{ format(values.rsi12) }}</dd></div>
        <div><dt>RSI24</dt><dd>{{ format(values.rsi24) }}</dd></div>
      </dl>
      <small v-if="values.length < 25">RSI 需要对应周期加一根日线，数据不足显示 —。</small>
    </template>
  </div>
</template>

<style scoped>
.readings { font-size:13px; font-variant-numeric:tabular-nums }
.heading { display:flex; justify-content:space-between; align-items:baseline; gap:4px; flex-wrap:wrap; margin:12px 0 6px }
.heading span,dt,small { color:var(--muted); font-size:12px }
dl { display:grid; grid-template-columns:repeat(3,1fr); margin:0; gap:4px }
dl div:last-child { text-align:right }
dl div:nth-child(2) { text-align:center }
dd { font-size:15px; margin:2px 0 0; font-weight:600 }
</style>
