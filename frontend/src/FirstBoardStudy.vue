<script setup lang="ts">
/** 五只留出股票的首板案例与独立的单股组合回放。 */
import { computed, onMounted, ref } from 'vue'
import DataList from '@/DataList.vue'
import MarketChart from '@/MarketChart.vue'
import { api, percent, tone } from '@/market'

interface Board {
  day:string
  previous:string
  end:string
  streak:number
  multiple?:number
  r5?:number
  k?:number
  d?:number
  j?:number
  macd?:number
  amount:number
  peers?:number
  status?:string
}
interface Example {
  name:string
  code:string
  hits:number
  n:number
  latest:Board|null
  longest:Board|null
}
const labels = {gate:'达标首名',matched:'同日量比对照',top:'每日模型首名',volume:'每日量比首名'}
interface Result {
  start:string
  stress:boolean
  key:keyof typeof labels
  total:number
  win:number|null
  drawdown:number
  n:number
  hits:number
  tradable:number
  captured:number
  closed:number
  target:number
  months:number
}
interface Report {
  examples:Example[]
  end:string
  total:number
  results:Result[]
  qualified:boolean
}
const report = ref<Report|null>()
const message = ref('读取首板研究…')
const longest = ref(false)
const early = ref(false)
const stress = ref(false)
const focus = ref('')
const before = ref(false)
const samples = computed(() => report.value?.examples.map(e => ({
  ...e, board:longest.value ? e.longest : e.latest
})) ?? [])
const selected = computed(() => samples.value.find(e => e.code === focus.value))
const metrics = computed(() => report.value?.results.filter(r => r.stress===stress.value
  && r.start.startsWith(early.value ? '2017' : '2024')) ?? [])
const main = computed(() => metrics.value.find(r => r.key === 'gate'))
function number(value?:number) { return value == null ? '—' : value.toFixed(2) }
onMounted(async () => {
  try {
    report.value = await api<Report|null>('study/first-board')
    if (!report.value) message.value = '暂无完整首板训练结果。'
  } catch { message.value = '首板研究读取失败，请刷新重试。' }
})
</script>

<template>
  <p v-if="!report">{{ message }}</p>
  <template v-else>
    <div class="actions switches">
      <h3>五股连板复盘</h3>
      <button :aria-pressed="!longest" @click="longest=false">最近一段</button>
      <button :aria-pressed="longest" @click="longest=true">2024 年以来最长</button>
    </div>
    <p>截至 {{ report.end }}，五股均未参与训练。五日涨幅、KDJ、MACD 取首板前一日，量比为首板成交量除以前五日均量。延续次数统计 2024 年以来次日继续封板次数 / 可比首板次数。</p>
    <DataList label="留出股票首板对照" :items="samples" :identify="r=>r.code" :reset="String(longest)"
      :fields="{股票:r=>r.name,首板日:r=>r.board?.day,连板:r=>r.board?.streak,前五日:r=>r.board?.r5,
        KDJ:r=>r.board?.j,MACD柱:r=>r.board?.macd,首板量比:r=>r.board?.multiple,同行封板:r=>r.board?.peers,
        延续次数:r=>r.hits,模型复核:r=>r.board?.status}">
      <template #股票="{row}">{{ row.name }} {{ row.code }}</template>
      <template #前五日="{row}">{{ row.board?.r5==null?'—':percent(row.board.r5) }}</template>
      <template #KDJ="{row}">{{ [row.board?.k,row.board?.d,row.board?.j].map(number).join(' / ') }}</template>
      <template #MACD柱="{row}">{{ row.board?.macd==null?'—':percent(row.board.macd) }}</template>
      <template #首板量比="{row}">{{ number(row.board?.multiple) }}</template>
      <template #延续次数="{row}">{{ row.hits }} / {{ row.n }}</template>
      <template #actions="{row}"><button v-if="row.board" @click="focus=row.code;before=false">看走势</button></template>
    </DataList>
    <p>MACD 柱按当日收盘价归一化。同行封板不含自身。池外指价格、成交额或连续行情不符合研究范围。按结果选出的案例仅供回看。</p>
    <template v-if="selected?.board">
      <div class="actions switches">
        <b>{{ selected.name }} · {{ selected.board.day }} 至 {{ selected.board.end }}</b>
        <button :aria-pressed="before" @click="before=!before">{{ before?'查看连板':'回到首板前' }}</button>
        <button @click="focus=''">收起</button>
      </div>
      <MarketChart batch="archive" :key="selected.code+selected.board.day+before" :code="selected.code"
        :day="before ? selected.board.previous : selected.board.end"/>
    </template>
    <div class="actions switches">
      <h3>4 万元单股全仓</h3>
      <button :aria-pressed="!early" @click="early=false">2024 年起</button>
      <button :aria-pressed="early" @click="early=true">2017～2023</button>
      <button :aria-pressed="!stress" @click="stress=false">标准费用</button>
      <button :aria-pressed="stress" @click="stress=true">压力费用</button>
    </div>
    <p v-if="main">达标组命中 {{ main.hits }} 次二板，其中 {{ main.tradable }} 次符合开盘买入条件，{{ main.captured }} 次实际买入并平仓。{{ report.qualified?'通过历史复核':'未通过跨期检验' }}，仅作研究。</p>
    <DataList label="首板单股账户" :items="metrics" :identify="r=>r.key" :reset="String(early)+stress"
      :fields="{方案:r=>labels[r.key],二板命中:r=>r.hits,命中可买:r=>r.tradable,平仓:r=>r.closed,交易胜率:r=>r.win,
        净收益:r=>r.total,最大回撤:r=>r.drawdown,月收益达标:r=>r.target}">
      <template #二板命中="{row}">{{ row.hits }} / {{ row.n }}</template>
      <template #净收益="{row}"><b :class="tone(row.total)">{{ percent(row.total) }}</b></template>
      <template #交易胜率="{row}">{{ row.win==null?'—':percent(row.win) }}</template>
      <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
      <template #月收益达标="{row}">{{ row.target }} / {{ row.months }}</template>
    </DataList>
    <p>{{ report.total.toLocaleString() }} 条首板样本。主板 1～10 元，成交额至少 1 亿元。按昨收一成估算涨停。首板后次日开盘低于信号价 103% 整分限价才尝试成交，买入后下一交易日收盘退出，停牌、跌停顺延。月收益达标指完整月份净收益至少 30%。</p>
  </template>
</template>

<style scoped>
.switches { padding:16px 20px 0; gap:8px; flex-wrap:wrap }
.switches h3 { font-size:15px; margin-right:10px }
.switches button[aria-pressed=true] { color:var(--accent); background:var(--soft); border-color:var(--soft) }
p { margin:10px 20px 14px; font-size:13px; color:var(--muted); line-height:1.7 }
</style>
