<script setup lang="ts">
/** 按信号时点展示启动研究，案例与账户单独复核。 */
import { computed, onMounted, ref } from 'vue'
import DataList from '@/DataList.vue'
import MarketChart from '@/MarketChart.vue'
import { api, percent, tone } from '@/market'

const props = defineProps<{timing:boolean; latest?:string}>()
const labels = {gate:'达标首名',matched:'同日量比首名',top:'每日模型首名',volume:'每日量比首名'}
const names:Record<string,string> = {
  price:'股价',change:'当日涨幅',r5:'五日涨幅',r20:'二十日涨幅',amount:'成交额',multiple:'量比',
  dry:'五日量能变化',spread:'振幅',location:'收盘位置',gap:'开盘缺口',ma5:'五日均线偏离',
  ma20:'二十日均线偏离',peak:'距前高',caps:'近期涨停次数',k:'K 值',d:'D 值',j:'J 值',
  macd:'MACD 柱',macd_delta:'MACD 变化',breadth:'市场上涨占比',limits:'市场涨停家数',industry:'行业上涨占比'
}
interface Stock { code:string; day:string; price:number }
interface Pick extends Stock {
  drivers:string[]; change:number; multiple:number; r5:number; score:number; threshold:number; limit:number
}
interface Example extends Stock {
  name:string; first:string; end:string; kind:string; opening:number; buy:boolean; reason:string
  rank?:number; pool:number; r5:number|null; multiple:number|null; k:number|null; d:number|null; macd:number|null
}
interface Metrics {
  key:keyof typeof labels; start:string; stress:boolean; hold?:number; n:number; hits:number
  closed:number; total:number; win:number|null; drawdown:number; tradable:number; captured:number
  written_off?:number; speed?:number[]; bought?:number; mature:number; touch:number[]; reached:number[]; realized:number[]
}
interface Study {
  end:string; qualified:boolean; current:Pick[]; leader?:Pick[]; recent:(Stock & {state:string})[]
  examples:Example[]; results:Metrics[]; scored:number
}
const study = ref<Study|null>()
const message = ref('正在读取收盘观察…')
const focus = ref<Stock>()
const longest = ref(false)
const early = ref(false)
const stress = ref(false)
const longer = ref(false)
const tab = ref('signals')
const tabs = {signals:'近期信号', examples:'五股回看', metrics:'账户回测'}
const pick = computed(()=>study.value?.current[0])
const leader = computed(()=>study.value?.leader?.[0])
const samples = computed(()=>study.value?.examples.filter(s=>s.kind===(longest.value?'longest':'latest')) ?? [])
const results = computed(()=>study.value?.results.filter(s=>s.start.startsWith(early.value?'2017':'2024')
  && s.stress===stress.value && (!props.timing || s.hold===(longer.value?5:2))) ?? [])
const main = computed(()=>results.value.find(s=>s.key==='gate'))
const fmt = (value:number|null)=>value==null?'—':value.toFixed(2)
function show(row:Stock) {
  focus.value = focus.value?.code===row.code && focus.value.day===row.day ? undefined : row
}
onMounted(async()=>{
  try {
    study.value = await api<Study|null>(props.timing?'study/timing':'study/anticipate')
    if (!study.value) message.value='暂无完整研究结果。'
  } catch { message.value='读取失败，请刷新重试。' }
})
</script>

<template>
  <p v-if="!study">{{ message }}</p>
  <template v-else>
    <div class="overview">
      <div class="actions">
        <strong>{{ study.end }} 收盘观察</strong>
        <span v-if="latest && latest>study.end" class="warn">历史结果 · 行情已更新至 {{ latest }}</span>
        <span class="warn">{{ study.qualified?'仅研究':'未通过跨期检验' }} · 不自动买入</span>
      </div>
      <p>仅观察当日涨幅低于 5%、近五日涨幅不超过 8% 的 1～10 元主板股。
        {{ timing?'次日开盘起三天内收盘涨到买价的 105%，此前含当天最低价守住买价的 97%，就算启动。无需涨停。':'下一交易日和再下一交易日连续收盘涨停才命中。' }}
      </p>
      <div v-if="pick" class="actions">
        <button @click="show(pick)">{{ pick.code }} · 看当日 K 线</button>
        <span>收盘 {{ fmt(pick.price) }} 元</span><span>当日 {{ percent(pick.change) }}</span>
        <span>近五日 {{ percent(pick.r5) }}</span><span>量比 {{ fmt(pick.multiple) }}</span>
        <span>模拟开盘须低于 {{ fmt(pick.limit) }} 元</span>
      </div>
      <template v-else>
        <strong>当天没有达到门槛的股票</strong>
        <div v-if="leader" class="actions">
          <button @click="show(leader)">查看首名 {{ leader.code }} 当日 K 线</button>
          <span>仅供对照 · 得分 {{ leader.score.toFixed(3) }}，门槛 {{ leader.threshold.toFixed(3) }}</span>
          <span>当日 {{ percent(leader.change) }} · 五日 {{ percent(leader.r5) }} · 量比 {{ fmt(leader.multiple) }}</span>
        </div>
      </template>
      <p v-if="!pick && leader">加分项为 {{ leader.drivers.map(key=>names[key]||key).join('、') }}。门槛取当季训练样本启动比例的三倍，分数不代表胜率。</p>
      <p v-if="pick">模型加分项为 {{ pick.drivers.map(key=>names[key]||key).join('、') }}。得分是门槛的 {{ fmt(pick.score/pick.threshold) }} 倍。开盘封板或价格超限跳过，日线无法确认秒板前是否能成交。</p>
    </div>
    <div class="actions tabs">
      <button v-for="(name,key) in tabs" :key="key" :aria-pressed="tab===key" @click="tab=key;focus=undefined">{{ name }}</button>
    </div>
    <div v-if="focus" class="chart">
      <div class="actions"><strong>{{ focus.code }} · 截至 {{ focus.day }}</strong><button @click="focus=undefined">收起</button></div>
      <MarketChart batch="archive" :key="focus.code+focus.day" :code="focus.code" :day="focus.day"/>
    </div>
    <template v-if="tab==='signals'">
      <p>最近 20 次达标首名，独立核验次日开盘与后续走势。持仓占用和卖出费用见账户回测。</p>
      <DataList label="近期信号" :items="study.recent" :identify="r=>r.day"
        :fields="{观察日:r=>r.day,股票:r=>r.code,收盘价:r=>r.price,事后核验:r=>r.state}">
        <template #收盘价="{row}">{{ fmt(row.price) }}</template>
        <template #actions="{row}"><button @click="show(row)">看当时</button></template>
      </DataList>
    </template>
    <template v-else-if="tab==='examples'">
      <div class="actions tabs">
        <button :aria-pressed="!longest" @click="longest=false;focus=undefined">最近一段</button>
        <button :aria-pressed="longest" @click="longest=true;focus=undefined">2024 年以来最长</button>
      </div>
      <p>五股未参与训练与账户回测。以历史首板为参照，回看前一天收盘时逐只放回股票池的排名。次日开盘仅作事后核验。</p>
      <DataList label="启动前案例" :items="samples" :identify="r=>r.code" :reset="String(longest)"
        :fields="{股票:r=>r.name,观察日:r=>r.day,当日排名:r=>r.rank,筛选结果:r=>r.reason,近五日:r=>r.r5,
          量比:r=>r.multiple,K与D:r=>r.k,MACD柱:r=>r.macd,次日开盘:r=>r.opening}">
        <template #股票="{row}">{{ row.name }}</template>
        <template #当日排名="{row}">{{ row.rank?row.rank+' / '+row.pool:'池外' }}</template>
        <template #近五日="{row}">{{ percent(row.r5) }}</template>
        <template #量比="{row}">{{ fmt(row.multiple) }}</template>
        <template #K与D="{row}">{{ fmt(row.k) }} / {{ fmt(row.d) }}</template>
        <template #MACD柱="{row}">{{ percent(row.macd) }}</template>
        <template #次日开盘="{row}">{{ fmt(row.opening) }} · {{ row.buy?'符合':'跳过' }}</template>
        <template #actions="{row}"><button @click="show(row)">看前一天</button></template>
      </DataList>
      <p>量比取当天成交量除以前五日均量。MACD 柱除以收盘价。连续行情不足时指标留空。</p>
    </template>
    <template v-else>
      <div class="actions tabs">
        <strong>4 万元单股全仓</strong>
        <button :aria-pressed="early" @click="early=!early">{{ early?'2017～2023':'2024 年起' }} · 切换时段</button>
        <button :aria-pressed="stress" @click="stress=!stress">{{ stress?'压力费用':'标准费用' }} · 切换</button>
        <button v-if="timing" :aria-pressed="longer" @click="longer=!longer">买入后第 {{ longer?5:2 }} 日退出 · 切换</button>
      </div>
      <p v-if="main?.speed">达标组 {{ main.n }} 次可核验，{{ main.bought }} 次开盘符合。第 1、2、3 天首次启动分别为 {{ main.speed.join('、') }} 次。</p>
      <p v-else-if="main">连续两板 {{ main.hits }} 次，其中开盘符合 {{ main.tradable }} 次，账户买入并平仓 {{ main.captured }} 次。</p>
      <DataList label="启动账户" :items="results" :identify="r=>r.key" :reset="String(early)+stress+longer"
        :fields="{方案:r=>labels[r.key],命中:r=>r.hits,平仓:r=>r.closed,胜率:r=>r.win,净收益:r=>r.total,最大回撤:r=>r.drawdown}">
        <template #命中="{row}">{{ row.hits }} / {{ row.n }}</template>
        <template #胜率="{row}">{{ row.win===null?'—':fmt(row.win)+'%' }}</template>
        <template #净收益="{row}"><b :class="tone(row.total)">{{ percent(row.total) }}</b></template>
        <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
      </DataList>
      <p v-if="results.some(r=>r.written_off)" class="warn">本组含持仓后行情终止的股票，按剩余价值为零核销并计入亏损笔。核销不代表真实卖出。</p>
      <p v-if="main?.speed">达标组有 {{ main.mature }} 次可买且满 20 日。达到 1.5 倍 / 2 倍的次数分别为盘中 {{ main.touch.join(' / ') }}、收盘 {{ main.reached.join(' / ') }}、本组实际模拟平仓净收益达标 {{ main.realized.join(' / ') }}。观察窗口可重叠。</p>
      <p>共 {{ study.scored.toLocaleString() }} 条滚动评分。开盘须低于观察日收盘价 103% 向下取整到分的限价，且未触及估算涨跌停。{{ timing?'':'买入后下一交易日收盘退出。' }}停牌或封跌停顺延。命中次数与扣费后的平仓胜率分开计算。</p>
    </template>
  </template>
</template>

<style scoped>
.actions { flex-wrap:wrap; gap:10px 18px }
.overview { margin:14px 20px; padding:14px 18px; background:var(--tint); border-radius:9px }
p { margin:10px 20px; color:var(--muted); font-size:13px; line-height:1.7 }
.overview p { margin:8px 0 }
.overview span { font-size:14px }
.warn { color:var(--amber) }
.tabs,.chart>.actions { margin:14px 20px; gap:8px }
.tabs button[aria-pressed=true] { color:var(--accent); background:var(--soft); border-color:var(--soft) }
</style>
