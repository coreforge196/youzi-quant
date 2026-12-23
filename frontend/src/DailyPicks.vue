<script setup lang="ts">
/** 同一份每日排名在选股和模拟盘共用，只提供行情入口。 */
import { computed } from 'vue'
import DataList from '@/DataList.vue'
import type { OfficialStock } from '@/flow'
import { percent, tone } from '@/market'

const props=defineProps<{
  /** 推荐对应的核验日。 */
  day:string
  /** 排名由服务端确定，搜索和排序不改动原名次。 */
  rows:OfficialStock[]
  /** 股票代码或名称。 */
  query?:string
}>()
const shown=computed(()=>props.rows.filter(r=>(r.name+r.code).includes(props.query??'')))
const fields={
  排名:(r:OfficialStock)=>r.rank,
  股票:(r:OfficialStock)=>r.name,
  行业:(r:OfficialStock)=>r.industry,
  收盘价:(r:OfficialStock)=>r.price,
  涨跌幅:(r:OfficialStock)=>r.change,
  观察依据:(r:OfficialStock)=>r.reason
}
</script>

<template>
  <DataList label="每日推荐排名" :items="shown" :fields="fields" :identify="r=>r.code"
    :reset="day+query" mobile-sort empty="没有匹配的股票">
    <template #排名="{row}"><b>{{ row.rank }}</b></template>
    <template #股票="{row}"><a :href="'#quotes?code='+row.code+'&day='+day">{{ row.name }} {{ row.code }}</a></template>
    <template #行业="{row}">{{ row.industry || '—' }}</template>
    <template #收盘价="{row}">{{ row.price.toFixed(2) }}</template>
    <template #涨跌幅="{row}"><span :class="tone(row.change)">{{ percent(row.change*100) }}</span></template>
    <template #观察依据="{row}"><div class="evidence"><div v-if="row.setup">{{ row.setup }}</div>{{ row.reason }}</div></template>
  </DataList>
</template>

<style scoped>
.evidence { white-space:normal; text-align:left; line-height:1.65; text-wrap:balance; max-width:36em }
:deep(th:last-child) { text-align:left }
b { color:var(--accent) }
</style>
