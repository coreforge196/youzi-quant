<script setup lang="ts">
/** 只比较首轮可评分股票，不因当前排序或状态变动重新分组。 */
import { computed } from 'vue'
import { percent, tone } from '@/market'
import type { Comparison } from '@/discovery'
const props=defineProps<{comparison:Comparison}>()
const groups=computed(()=>[
  {name:'首轮前十',...props.comparison.top},
  {name:'其余股票',...props.comparison.rest},
  {name:'全体评分股',...props.comparison.all}
])
</script>
<template>
  <details class="compare">
    <summary>首轮复盘 · {{ comparison.reference.slice(11) }} 分组
      <span v-if="comparison.top.mean!=null" :class="tone(comparison.top.mean)">前十平均变化 {{ percent(comparison.top.mean) }}</span>
      <span v-else>前十暂无后续报价</span>
    </summary>
    <div class="groups">
      <div v-for="g in groups" :key="g.name">
        <b>{{ g.name }}</b>
        <strong :class="tone(g.mean)">{{ percent(g.mean) }}</strong>
        <p>可比较 {{ g.valid }} / {{ g.total }} 只 · 上涨 {{ g.valid ? g.up : '—' }} 只</p>
      </div>
    </div>
    <p>固定该日首个有评分轮次的名单，保留后续失效股。仅对本轮有更新交易时段报价的股票计算相对首轮的平均价格变化。缺报价不补零，未考虑交易成本和可成交性。</p>
  </details>
</template>
<style scoped>
.compare { border-top:1px solid var(--grid); margin-top:10px; padding-top:10px }
summary { cursor:pointer; color:var(--accent); font-weight:600 }
summary span { margin-left:12px; display:inline-block }
.groups { display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:14px; color:var(--ink); margin:12px 0 }
.groups>div { padding:12px; background:var(--tint); border-radius:7px }
strong { float:right; font-size:15px }
p { margin:4px 0 0; color:var(--muted) }
</style>
