<script setup lang="ts">
/** 按强行情周展示每天的真实账户变化。 */
import { percent } from '@/market'
import DataList from '@/DataList.vue'

interface Sample {
  days:number
  average:number|null
  worst:number|null
  best:number|null
  floor:number
  goal:number
  flat:number
}
interface StrongWeek {
  start:string
  end:string
  total:number
  broad:number
  index:number
  daily:number[]
  floor:boolean
  goal:boolean
}
export interface DailyTarget {
  overall:Sample
  strong:Sample
  weeks:StrongWeek[]
  floor:number
  goal:number
  best:number|null
}
export interface MarketWeeks {
  complete:number
  missing:number
  index_end:string|null
}
defineProps<{data:DailyTarget,market:MarketWeeks,reset:string}>()
</script>

<template>
  <div class="daily-goals">
    <p>上证指数周涨，且至少 3 天有六成以上有效主板股票上涨，才记作强行情周。仅供事后复盘，空仓日计入。指数截至 {{ market.index_end??'暂无' }}，完整五天周 {{ market.complete }} 个，行情缺失 {{ market.missing }} 个。</p>
    <p>按 4 万元本金，首日 2% 为 800 元，5% 为 2,000 元。连续五天复利分别为 10.41% 和 27.63%。按未舍入的日净收益逐天判断。</p>
    <DataList label="账户日收益目标" :items="[{name:'强行情周',...data.strong},{name:'全部交易日',...data.overall}]" :identify="r=>r.name" :reset="reset"
      :fields="{范围:r=>r.name,天数:r=>r.days,持平:r=>r.flat,日均:r=>r.average,最好一天:r=>r.best,最差一天:r=>r.worst,'≥ 2% 天数':r=>r.floor,'≥ 5% 天数':r=>r.goal}">
      <template #日均="{row}">{{ percent(row.average) }}</template>
      <template #最好一天="{row}">{{ percent(row.best) }}</template>
      <template #最差一天="{row}">{{ percent(row.worst) }}</template>
    </DataList>
    <p>共 {{ data.weeks.length }} 个强行情周，连续五天每天 ≥ 2% 的有 {{ data.floor }} 周，每天 ≥ 5% 的有 {{ data.goal }} 周。最佳周净收益 {{ percent(data.best) }}。</p>
    <DataList label="强行情周逐日收益" :items="[...data.weeks].reverse()" :identify="r=>r.start" :reset="reset" empty="尚无符合条件的完整交易周"
      :fields="{周一日期:r=>r.start,沪指周涨幅:r=>r.index,普涨天数:r=>r.broad,周一:r=>r.daily[0],周二:r=>r.daily[1],周三:r=>r.daily[2],周四:r=>r.daily[3],周五:r=>r.daily[4],账户周收益:r=>r.total}">
      <template #沪指周涨幅="{row}">{{ percent(row.index) }}</template>
      <template #周一="{row}">{{ percent(row.daily[0]) }}</template>
      <template #周二="{row}">{{ percent(row.daily[1]) }}</template>
      <template #周三="{row}">{{ percent(row.daily[2]) }}</template>
      <template #周四="{row}">{{ percent(row.daily[3]) }}</template>
      <template #周五="{row}">{{ percent(row.daily[4]) }}</template>
      <template #账户周收益="{row}"><b>{{ percent(row.total) }}</b></template>
    </DataList>
  </div>
</template>

<style scoped>
p { margin:10px 18px; line-height:1.75; color:var(--muted); font-size:13px }
</style>
