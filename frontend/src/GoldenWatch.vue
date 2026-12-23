<script setup lang="ts">
/** 收盘均线与金叉观察。筛选只改变观察列表，不写入模拟盘。 */
import { computed, ref } from 'vue'
import DataList from '@/DataList.vue'
import { percent, tone } from '@/market'
import type { GoldenStock } from '@/flow'

const props=defineProps<{
  /** 收盘日期。 */
  day:string
  /** 同日按成交额降序的全量命中。 */
  rows:GoldenStock[]
}>()
const combined=ref(false)
const pool=computed(()=>props.rows.filter(row=>combined.value ? row.fresh && row.volume : !row.earlier))
const medium=ref(true)
const volume=ref(false)
const fresh=ref(false)
const near=ref(false)
const query=ref('')
const shown=computed(()=>pool.value.filter(r=>
  (combined.value || ((!medium.value || r.medium) && (!volume.value || r.volume) &&
    (!fresh.value || r.fresh) && (!near.value || r.near))) && (r.name+r.code).includes(query.value)))
const fields={
  股票:(r:GoldenStock)=>r.name, 收盘价:(r:GoldenStock)=>r.price, 涨跌幅:(r:GoldenStock)=>r.change,
  均线:(r:GoldenStock)=>Number(r.fresh), MACD:(r:GoldenStock)=>r.phase,
  估算流通市值:(r:GoldenStock)=>r.cap, 换手率:(r:GoldenStock)=>r.turn,
  较前五日均量:(r:GoldenStock)=>r.ratio, 成交额:(r:GoldenStock)=>r.amount
}
</script>

<template>
  <div class="filters">
    <button :aria-pressed="combined" @click="combined=!combined">{{ combined?'返回自选条件':'上穿放量组合' }}</button>
    <template v-if="!combined">
    <label><input type="checkbox" v-model="medium"/>流通 20～150 亿且换手 ≥ 1%</label>
    <label><input type="checkbox" v-model="volume"/>放量 1.2～2.5 倍且未下跌</label>
    <label><input type="checkbox" v-model="fresh"/>MA5 今日上穿 MA20</label>
    <label><input type="checkbox" v-model="near"/>仅临近金叉</label>
    </template>
    <input type="search" v-model.trim="query" placeholder="名称或代码" aria-label="搜索金叉观察"/>
  </div>
  <p>{{ day }} 收盘 · {{ shown.length }} / {{ pool.length }} 只 · 仅供观察，不自动买入。</p>
  <p v-if="combined">MA5 今日上穿 MA20，MACD 临近金叉或仍为红柱，含早前金叉。成交量为前五日均量的 1.2～2.5 倍，收盘未下跌，不限流通盘。</p>
  <p v-else>MA5 高于 MA20，MACD 临近金叉或近 3 日金叉后红柱持续放大。</p>
  <p>临近指绿柱连续两日回升，DIF 与 DEA 的差距不超过收盘价的 0.1%，仍可能不交叉。按连续可比日线计算，断档后重新累计 60 日。</p>
  <DataList label="金叉观察" mobile-sort :items="shown" :fields="fields" :identify="r=>r.code"
    :reset="[day,combined,medium,volume,fresh,near,query].join('/')" empty="当前条件没有匹配股票，可取消部分筛选">
    <template #股票="{row}"><a :href="'#quotes?code='+row.code+'&day='+day">{{ row.name }} {{ row.code }}</a></template>
    <template #收盘价="{row}">{{ row.price.toFixed(2) }}</template>
    <template #涨跌幅="{row}"><span :class="tone(row.change)">{{ percent(row.change*100) }}</span></template>
    <template #均线="{row}">{{ row.fresh?'今日上穿':'MA5 在上' }}</template>
    <template #MACD="{row}">{{ row.phase }}</template>
    <template #估算流通市值="{row}">{{ row.cap==null?'—':row.cap.toFixed(1)+' 亿' }}</template>
    <template #换手率="{row}">{{ row.turn==null?'—':row.turn.toFixed(2)+'%' }}</template>
    <template #较前五日均量="{row}">{{ row.ratio.toFixed(2) }} 倍</template>
    <template #成交额="{row}">{{ row.amount.toFixed(2) }} 亿</template>
  </DataList>
</template>

<style scoped>
.filters { display:flex; align-items:center; gap:10px 18px; flex-wrap:wrap; padding:12px 18px 4px }
.filters label { display:flex; gap:6px; align-items:center; color:var(--text); font-size:13px }
.filters input[type=checkbox] { width:16px; height:16px; min-height:0; accent-color:var(--accent) }
.filters input[type=search] { max-width:160px; margin-left:auto }
p { margin:8px 18px; font-size:13px; color:var(--muted); line-height:1.6 }
</style>
