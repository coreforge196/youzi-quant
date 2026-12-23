<script setup lang="ts">
/** 展示当时量价和已公开的营业部买入榜，保留单日证据供核对。 */
import { computed, onMounted, ref } from 'vue'
import { api, percent, tone } from '@/market'
import DataList from '@/DataList.vue'
import MarketChart from '@/MarketChart.vue'

interface Evidence { day:string; name:string; stocks:number }
interface Stock {
  code:string; name:string; price:number; r5:number; r20:number; amount:number; active:number
  distance:number; buy_days:number|null; evidence:Evidence[]
}
interface Board { start:string|null; end:string|null; covered:number; rows:Stock[] }

const data=ref<Board>()
const error=ref('')
const picked=ref('')
const tab=ref(2)
const modes=['全部量价达标','有买入记录','反复上榜']
const rows=computed(()=>(data.value?.rows??[]).filter(r=>(r.buy_days??0)>=tab.value))
const focus=computed(()=>rows.value.find(r=>r.code===picked.value)??rows.value[0])
const chart=ref(false)
onMounted(async()=>{
  try {
    data.value=await api<Board>('active-flow')
    if (data.value.covered<20) tab.value=0
  } catch {
    error.value='读取失败，请重新核对日线状态。'
  }
})
</script>

<template>
  <section class="flow-board">
    <div class="actions heading">
      <h2>活跃强股</h2>
      <span v-if="data?.start">{{ data.start }} 至 {{ data.end }} · 买入榜 {{ data.covered }}/20 日</span>
      <a href="#screener?strategy=breakout">查看盘中确认</a>
    </div>
    <p v-if="!data">{{ error || '读取核验行情…' }}</p>
    <p v-else-if="!data.start">需要连续 20 个交易日的核验行情。<a href="#quotes?tab=data">更新日线</a></p>
    <template v-else>
      <div class="actions filters">
        <button v-for="id in [2,1,0]" :key="id" :aria-pressed="tab===id" :disabled="id>0 && data.covered<20"
          @click="tab=id;picked='';chart=false">{{ modes[id] }}</button>
        <span>{{ rows.length }} 只</span>
      </div>
      <p v-if="data.covered<20">公开榜单未齐，仅列量价达标股。增量更新时会补采缺失日期。</p>
      <p v-else>反复上榜指近 20 日至少两天有活跃营业部登上该股单日买入榜。营业部可能不同，记录无法确认具体游资身份或持仓。</p>
      <DataList label="活跃强股" :items="rows" :identify="r=>r.code" :reset="tab"
        :fields="{股票:r=>r.name,收盘:r=>r.price,强势日:r=>r.active,买入榜天数:r=>r.buy_days,五日均额:r=>r.amount,近五日:r=>r.r5,近二十日:r=>r.r20,距前高:r=>r.distance}"
        @page-rows="page=>{if(!page.some(r=>r.code===focus?.code))picked=page[0]?.code??''}"
        empty="没有符合条件的股票，继续等待">
        <template #股票="{row}"><button :aria-pressed="row.code===focus?.code" @click="picked=row.code">{{ row.name }} {{ row.code }}</button></template>
        <template #收盘="{row}">{{ row.price.toFixed(2) }}</template>
        <template #五日均额="{row}">{{ row.amount.toFixed(2) }} 亿</template>
        <template #近五日="{row}"><b :class="tone(row.r5)">{{ percent(row.r5) }}</b></template>
        <template #近二十日="{row}"><b :class="tone(row.r20)">{{ percent(row.r20) }}</b></template>
        <template #距前高="{row}">{{ row.distance.toFixed(2) }}%</template>
      </DataList>
      <details>
        <summary>哪些股票会入选？</summary>
        <p>近 20 日至少两天涨幅 ≥ 3% 且当日成交 ≥ 1 亿元，五日均额 ≥ 1 亿元。收盘和五日均线均不低于二十日均线，距离窗口最高收盘不超过 8%。当日涨幅低于 3%，五日不超 8%，二十日在 0～20%。</p>
        <p>活跃营业部在窗口内至少买入上榜 3 只不同主板股。按日期去重，排除多日累计、机构专用和股通等通道。买入榜无法判断净买入。公开买入记录只供研究，不改变逆势补位的正式排名。</p>
      </details>
      <template v-if="focus">
        <div class="actions heading">
          <h3>{{ focus.name }} · 买入记录</h3>
          <button @click="chart=!chart">{{ chart?'收起走势':'看日 K' }}</button>
          <a href="https://data.eastmoney.com/Stock/tradedetail.html" target="_blank" rel="noopener noreferrer">核对东方财富原榜</a>
        </div>
        <MarketChart v-if="chart && data.end" batch="archive" :key="focus.code+data.end" :day="data.end" :code="focus.code"/>
        <DataList label="公开买入记录" :items="focus.evidence" :identify="r=>r.day+r.name" :reset="focus.code"
          :fields="{日期:r=>r.day,买入营业部:r=>r.name,窗口内上榜主板股数:r=>r.stocks}"
          :empty="data.covered<20?'数据未齐，暂不统计':'窗口内未见符合口径的记录'"/>
      </template>
    </template>
  </section>
</template>

<style scoped>
.heading,.filters { padding:16px 20px 0; flex-wrap:wrap; gap:10px }
.heading:last-of-type { padding-bottom:14px }
.heading a { margin-left:auto }
span,p { font-size:13px; color:var(--muted) }
p { margin:10px 20px 14px; line-height:1.7 }
details { padding:14px 20px; border-bottom:1px solid var(--border) }
summary { cursor:pointer; color:var(--accent); font-size:14px }
button[aria-pressed=true] { background:var(--soft); color:var(--accent); border-color:var(--soft) }
</style>
