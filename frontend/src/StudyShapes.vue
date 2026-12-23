<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
/** 盘中报价与上个交易日截止的完整日线分开展示。 */
import { computed, ref } from 'vue'
import { percent, tone } from '@/market'
import type { Setup } from '@/study'
import DataList from '@/DataList.vue'
import MarketChart from '@/MarketChart.vue'
const props=defineProps<{shapes:Setup[],prior:string}>()
const state=ref('')
const query=ref('')
const focus=ref('')
const states=computed(()=>Array.from(new Set(props.shapes.map(s=>s.state))))
const rows=computed(()=>props.shapes.filter(s=>(!state.value || state.value===s.state) &&
  (s.name+s.code).includes(query.value.trim())))
const selected=computed(()=>rows.value.find(s=>s.code===focus.value) ?? rows.value[0])
function align(items:Setup[]){
  if(items.length && !items.some(s=>s.code===focus.value)) focus.value=items[0].code
}
</script>
<template>
  <div class="list-filters">
    <SelectField>
      <select v-model="state" aria-label="启动形态">
        <option value="">全部形态</option>
        <option v-for="s in states" :key="s">{{ s }}</option>
      </select>
    </SelectField>
    <input v-model="query" type="search" placeholder="名称或代码" aria-label="查找形态股票"/>
    <span>近五日收盘高低比 ≤ 1.06 · 五日均量较此前五日至少减少 20%</span>
  </div>
  <div class="split">
    <div>
      <DataList label="启动形态" :items="rows" :identify="r=>r.code" :reset="state+query" @page-rows="align"
        :fields="{股票:r=>r.name,当轮状态:r=>r.state,现价:r=>r.price,涨幅:r=>r.change,五日量比:r=>r.ratio}">
        <template #股票="{row}">
          <button :aria-pressed="row.code===selected?.code" @click="focus=row.code">{{ row.name }} {{ row.code }}</button>
        </template>
        <template #现价="{row}">{{ row.price.toFixed(2) }}</template>
        <template #涨幅="{row}"><b :class="tone(row.change)">{{ percent(row.change) }}</b></template>
        <template #五日量比="{row}">{{ row.ratio.toFixed(2) }}</template>
      </DataList>
    </div>
    <div v-if="selected" class="details">
      <h2>{{ selected.name }} · {{ selected.state }}</h2>
      <p>{{ selected.time }} 快照 {{ selected.price.toFixed(2) }} 元 · 五日支撑 {{ selected.support.toFixed(2) }} · 五日压力 {{ selected.pressure.toFixed(2) }}</p>
      <p>距压力 2% 内列为临近。日内最高涨幅达 3% 优先标为已拉升。下图仅到 {{ prior }}，图中形态使用独立的 20 日窗口。</p>
      <MarketChart batch="" :day="prior" :code="selected.code"/>
    </div>
  </div>
</template>
<style scoped>
.split { display:grid; grid-template-columns:minmax(460px,1fr) minmax(450px,1.1fr) }
.split>div { min-width:0 }
.details { border-left:1px solid var(--border); padding-top:14px }
h2,p { margin:0 16px 6px }
p,span { color:var(--muted); font-size:13px }
input,select { border:1px solid var(--border); padding:7px 10px; border-radius:6px; max-width:180px }
button[aria-pressed=true] { background:var(--soft); border-color:var(--accent) }
.split :deep(td),.split :deep(th) { padding-inline:8px }
@media(max-width:1220px){.split {grid-template-columns:minmax(0,1fr)} .details {border-left:0; border-top:1px solid var(--border)}}
</style>
