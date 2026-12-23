<script setup lang="ts">
/** 独立显示模型当日观察与到期后的真实走势，不向模拟盘发单。 */
import { computed, onMounted, ref, watch } from 'vue'
import { api, percent, tone } from '@/market'
import DataList from '@/DataList.vue'
import TimingStudy from '@/TimingStudy.vue'
import FirstBoardStudy from '@/FirstBoardStudy.vue'
import MarketChart from '@/MarketChart.vue'

type Target='chain'|'jump'
interface Signal {
  code:string
  price:number
  multiple:number
  change:number
  r5:number
  sector:string|null
  score:number
  threshold:number
}
interface Outcome {
  code:string
  day:string
  end:string
  multiple:number
  price:number
  hit:boolean
  caps:string[]
  peak:number
  allowed:boolean
  closed:boolean
  net:number|null
  entry:string|null
  exit:string|null
}
const labels={gate:'达标首名',matched:'同日量比首名',top:'每日模型首名',volume:'每日量比首名'}
interface Metrics {
  target:Target
  key:keyof typeof labels
  start:string
  stress:boolean
  hits:number
  n:number
  signals:number
  rate:number|null
  allowed:number
  captured:number
  total:number
  win:number|null
  drawdown:number
  annual:number
  closed:number
}
interface Report {
  end:string
  total:number
  qualified:Target[]
  cases:Record<Target,Outcome[]>
  current:Record<Target,Signal[]>
  results:Metrics[]
}
defineProps<{latest?:string}>()
const view = new URLSearchParams(location.hash.split('?')[1]).get('view')
const mode = ref(view==='first' || view==='before' ? view : view==='chain' || view==='jump' ? 'history' : 'timing')
const target=ref<Target>(view==='jump' ? 'jump' : 'chain')
const report=ref<Report|null>()
const message=ref('读取本地训练结果…')
const chosen=ref<Outcome>()
const showing=ref<'history'|'current'>('history')
const early=ref(false)
const stress=ref(false)
const before=ref(false)
const history=computed(()=>report.value?.cases[target.value]??[])
const success=computed(()=>history.value.find(r=>r.hit))
const miss=computed(()=>history.value.find(r=>!r.hit))
const current=computed(()=>report.value?.current[target.value][0])
const groups=computed(()=>report.value?.results.filter(r=>r.target===target.value
  && r.start.startsWith(early.value?'2017':'2024') && r.stress===stress.value)??[])
const recent=computed(()=>report.value?.results.find(r=>r.target===target.value
  && r.key==='gate' && !r.stress && r.start.startsWith('2024')))
const chart=ref<HTMLElement>()
function choose(row:Outcome|undefined,scroll=false) {
  chosen.value=row
  before.value=false
  showing.value='history'
  if(scroll) chart.value?.scrollIntoView({block:'start'})
}
watch([target,report],()=>choose(success.value??miss.value))
onMounted(async()=>{
  try {
    report.value=await api<Report|null>('study/burst')
    if(!report.value) message.value='暂无完整的急涨与连板训练结果。'
  } catch {message.value='读取训练结果失败，请稍后重试。'}
})
function rate(value:number|null) {
  return value==null?'—':value.toFixed(2)+'%'
}
</script>

<template>
  <section class="burst" aria-label="急涨与连板">
    <div class="actions heading">
      <h2>急涨与连板</h2>
      <button :aria-pressed="mode==='timing'" @click="mode='timing'">启动前观察</button>
      <button :aria-pressed="mode==='before'" @click="mode='before'">首板前一日</button>
      <button :aria-pressed="mode==='first'" @click="mode='first'">首板进二板</button>
      <button :aria-pressed="mode==='history' && target==='chain'" @click="mode='history';target='chain'">五日内连板</button>
      <button :aria-pressed="mode==='history' && target==='jump'" @click="mode='history';target='jump'">三日内急涨</button>
      <span v-if="mode==='history' && report">离线研究 · 截至 {{ report.end }}</span>
    </div>
    <TimingStudy v-if="mode==='timing' || mode==='before'" :key="mode" :timing="mode==='timing'" :latest="latest"/>
    <FirstBoardStudy v-else-if="mode==='first'"/>
    <p v-else-if="!report">{{ message }}</p>
    <template v-else>
      <p>{{ target==='chain'?'后 5 个交易日内，至少连续两天收盘达到估算涨停价。':'后 3 个交易日内，至少一次收盘较信号日上涨 15% 或更多。' }}仅研究 1～15 元的主板非 ST 股。{{ report.qualified.includes(target)?'达到历史复核条件。':'未通过跨期检验。' }}不触发模拟委托。</p>
      <dl v-if="recent">
        <div><dt>2024 年起事件命中</dt><dd>{{ recent.hits }} / {{ recent.n }}</dd></div>
        <div><dt>事件命中率</dt><dd>{{ rate(recent.rate) }}</dd></div>
        <div><dt>命中且次日可买</dt><dd>{{ recent.allowed }} 次</dd></div>
        <div><dt>命中且模拟已平仓</dt><dd>{{ recent.captured }} 笔</dd></div>
      </dl>
      <div ref="chart" class="actions review">
        <button :aria-pressed="showing==='current'" @click="showing='current'">截止日观察</button>
        <button :disabled="!success" :aria-pressed="showing==='history' && chosen===success" @click="choose(success)">最近命中</button>
        <button :disabled="!miss" :aria-pressed="showing==='history' && chosen===miss" @click="choose(miss)">最近落空</button>
        <button v-if="showing==='history' && chosen" class="toggle" :aria-pressed="before" @click="before=!before">{{ before?'显示后续走势':'回到信号日' }}</button>
      </div>
      <template v-if="showing==='current'">
        <p v-if="latest && latest>report.end" class="alert">已归档更新日期的行情，以下为 {{ report.end }} 历史观察。</p>
        <template v-if="current">
          <h3>{{ current.code }}　{{ current.sector }} · {{ report.end }} 收盘 {{ current.price.toFixed(2) }} 元</h3>
          <p>成交量为前五日均量的 {{ current.multiple.toFixed(2) }} 倍，单日 {{ percent(current.change) }}，五日 {{ percent(current.r5) }}。模型分 {{ current.score.toFixed(4) }}，门槛 {{ current.threshold.toFixed(4) }}。分数只用于排序，不能解释为成功概率。</p>
          <MarketChart batch="archive" :code="current.code" :day="report.end"/>
        </template>
        <p v-else>该日没有达到模型门槛的候选。</p>
      </template>
      <template v-else-if="chosen">
        <h3>历史回看 · {{ chosen.code }}　{{ chosen.day }} 收盘 {{ chosen.price.toFixed(2) }} 元　放量 {{ chosen.multiple.toFixed(2) }} 倍</h3>
        <p v-if="before">仅显示信号日及此前行情。此案例按事后结果选取。</p>
        <p v-else>蓝色虚线为信号日，「板」为估算收盘涨停，「出」为模拟卖出。至 {{ chosen.end }} 最高收盘涨幅 <b :class="tone(chosen.peak)">{{ percent(chosen.peak) }}</b>。
          <template v-if="chosen.net!=null">标准费用模拟 {{ chosen.entry }} 买入，{{ chosen.exit }} 卖出，单笔净收益 <b :class="tone(chosen.net)">{{ percent(chosen.net) }}</b>。</template>
          <template v-else>{{ chosen.allowed?'价格条件允许，账户无已平仓记录。':'次日开盘未满足买入条件。' }}</template>
        </p>
        <MarketChart batch="archive" :key="chosen.code+chosen.day+before" :code="chosen.code" :day="before?chosen.day:chosen.exit && chosen.exit>chosen.end?chosen.exit:chosen.end"
          :replay="{day:chosen.day,caps:before?[]:chosen.caps,exit:before?null:chosen.exit}"/>
      </template>
      <h3>历史信号 · 2024 年起</h3>
      <p>每天只跟踪分数超过或达到门槛的第一名，仅列已完整观察的信号，包括未命中。按昨收的 110% 四舍五入到分估算涨停，特殊限价可能有偏差。</p>
      <DataList label="急涨与连板信号" :items="history" :identify="r=>r.day" :reset="target"
        :fields="{信号日:r=>r.day,代码:r=>r.code,收盘:r=>r.price,量比:r=>r.multiple,事件:r=>r.hit?'命中':'未中',最高收盘涨幅:r=>r.peak,单笔净收益:r=>r.net}">
        <template #量比="{row}">{{ row.multiple.toFixed(2) }}</template>
        <template #最高收盘涨幅="{row}">{{ percent(row.peak) }}</template>
        <template #单笔净收益="{row}">{{ row.net==null?'—':percent(row.net) }}</template>
        <template #actions="{row}"><button @click="choose(row,true)">看走势</button></template>
      </DataList>
      <div class="actions heading">
        <h2>账户对照</h2>
        <button :aria-pressed="!early" @click="early=false">2024 年起</button>
        <button :aria-pressed="early" @click="early=true">2017～2023</button>
        <button :aria-pressed="!stress" @click="stress=false">标准费用</button>
        <button :aria-pressed="stress" @click="stress=true">压力费用</button>
      </div>
      <p>每天从量比前 12 中取首名，达标组还要求分数达到训练期事件占比的 1.5 倍。事件命中率按完整观察次数计算，交易胜率按扣费平仓笔数计算。每段 4 万元，最多三仓，单股预算 1/6，次日开盘低于信号价 103% 整分限价才尝试买入，买入后第 3 个交易日到期，遇停牌、跌停顺延。</p>
      <DataList label="急涨与连板账户" :items="groups" :identify="r=>r.key" :reset="target+early+stress"
        :fields="{方案:r=>labels[r.key],信号:r=>r.signals,可核对:r=>r.n,命中:r=>r.hits,命中率:r=>r.rate,平仓:r=>r.closed,交易胜率:r=>r.win,净收益:r=>r.total,年化:r=>r.annual,最大回撤:r=>r.drawdown}">
        <template #命中率="{row}">{{ rate(row.rate) }}</template>
        <template #交易胜率="{row}">{{ rate(row.win) }}</template>
        <template #净收益="{row}">{{ percent(row.total) }}</template>
        <template #年化="{row}">{{ percent(row.annual) }}</template>
        <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
      </DataList>
    </template>
  </section>
</template>

<style scoped>
.heading,.review { gap:8px; flex-wrap:wrap; padding:16px 20px 4px }
h2 { margin-right:10px }
.heading span,.toggle { margin-left:auto }
.heading span,dt,p { color:var(--muted); font-size:13px; line-height:1.7 }
h3 { font-size:15px; margin:16px 20px 6px }
p { margin:8px 20px 14px }
.alert { color:var(--amber) }
.actions button[aria-pressed=true] { color:var(--accent); background:var(--soft); border-color:var(--soft) }
.review { border-top:1px solid var(--border); scroll-margin-top:80px }
dl { display:grid; grid-template-columns:repeat(4,1fr); margin:12px 20px 16px; gap:12px; padding:12px 16px; background:var(--tint); border-radius:8px }
dd { margin:4px 0 0; font-size:20px; font-weight:650 }
@media(max-width:700px) {
  .actions button { padding:7px 10px; font-size:13px }
  dl { grid-template-columns:repeat(2,1fr) }
  .toggle,.heading span { margin-left:0 }
}
</style>
