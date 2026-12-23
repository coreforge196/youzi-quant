<script setup lang="ts">
/** 将同一截止日的价量、买点、持有风险并排展示。 */
import { computed, ref, watch } from 'vue'
import { Activity, Crosshair, ShieldCheck, ChartNoAxesCombined } from 'lucide-vue-next'
import type { LiveCandle } from '@/useLiveCandle'
import TechnicalReadings from '@/TechnicalReadings.vue'
import TimingSummary from '@/TimingSummary.vue'
import MarketChart from '@/MarketChart.vue'
import { percent, tone, type Bar } from '@/market'
import OutlookHistory from '@/OutlookHistory.vue'
import { useOutlook } from '@/useOutlook'

const props=defineProps<{code:string,day:string,basis?:number,name?:string,live?:boolean,tab?:'entry'|'holding'|'technical'|'similar'|'data'}>()
const emit=defineEmits<{verified:[]}>()
const {report,error}=useOutlook(props)
const confirmed=ref<Bar>()
const snapshot=ref<LiveCandle>()
const bar=computed(()=>snapshot.value?.bar ?? confirmed.value)
const entry=computed(()=>report.value?.entry)
const thirdDay=computed(()=>entry.value?.rates.find(item=>item.days===3))
const trend=computed(()=>report.value?.trend)
const indicators=computed(()=>report.value?.technical ?? report.value?.indicators)
const source=ref<'timing'|'portfolio'|'breakout'>('portfolio')
const latestCoil = computed(()=>report.value?.coils?.at(-1))
const latestBreakout = computed(()=>report.value?.breakout?.events.filter(e=>e.kind==='signal').at(-1))
watch([()=>props.code,()=>props.day],()=>{ source.value='portfolio' })
const selection=computed(()=>report.value?.[source.value])
watch(report,value=>{
  if (value && source.value==='breakout' && !value.breakout) source.value='portfolio'
  if (value && source.value==='portfolio' && !value.portfolio) source.value='timing'
})
const change=computed(()=>{
  if (snapshot.value) return snapshot.value.change
  const r=report.value
  return r?.previous ? (r.close/r.previous-1)*100 : null
})
const onDate=computed(()=>!!snapshot.value || bar.value?.[0]===props.day)
const price=computed(()=>snapshot.value?.bar[1] ?? report.value?.close ?? (onDate.value ? bar.value?.[1] : undefined))
const holding=computed(()=>{
  if (report.value?.weak) return '转弱，复核退出'
  if (!trend.value || !report.value) return '核对支撑'
  return report.value.close>=trend.value.ma20?'趋势保持':'低于 20 日线'
})
watch(report,r=>{
  if (r) sessionStorage.setItem('quote-last',props.code)
})
</script>

<template>
  <div class="workspace">
    <section v-if="tab!=='similar'" class="market-view" aria-label="个股价量">
      <div class="tape">
        <div class="identity">
          <h2>{{ report?.name || name || code }}</h2>
          <span>{{ report?.name || name ? code+' · ' : '' }}{{ snapshot ? snapshot.bar[0]+' '+snapshot.time : day+' 收盘' }}</span>
        </div>
        <div class="last" :class="tone(change)">
          <strong>{{ price?.toFixed(2) ?? '—' }}</strong>
          <b v-if="change!=null">{{ percent(change) }}</b>
        </div>
        <dl v-if="bar && onDate">
          <div><dt>开盘</dt><dd>{{ bar[2]?.toFixed(2) ?? '—' }}</dd></div>
          <div><dt>最高</dt><dd>{{ bar[3]?.toFixed(2) ?? '—' }}</dd></div>
          <div><dt>最低</dt><dd>{{ bar[4]?.toFixed(2) ?? '—' }}</dd></div>
          <div><dt>成交额</dt><dd>{{ bar[6]!=null ? (bar[6]/10000).toFixed(2)+' 亿' : '—' }}</dd></div>
        </dl>
      </div>
      <p v-if="bar && !onDate" class="warning">所选日无有效 K 线，图表止于 {{ bar[0] }}。</p>
      <p v-if="report?.macd_phase" class="macd-phase">MACD · {{ report.macd_phase }} <small>{{ day }} 收盘 · 按参考昨收衔接</small></p>
      <MarketChart batch="archive" :day="day" :code="code" :live="live" :timing="selection" :coils="report?.coils" :breakout-available="!!report?.breakout" v-model:source="source" @latest="confirmed=$event" @snapshot="snapshot=$event" @verified="emit('verified')"/>
    </section>

    <section v-if="tab!=='similar' || !report" class="review" aria-label="短线分析">
      <div v-if="!report" :role="error?'alert':'status'">{{ error || '正在核对历史行情…' }}</div>
      <template v-else>
        <p v-if="source==='timing' && !report.portfolio" class="asof">正式模型暂无记录，以下仅为技术观察。</p>
        <p v-if="snapshot" class="asof">买点与退出条件依据 {{ day }} 收盘数据</p>
        <TimingSummary v-if="selection && (!tab || tab==='entry' || tab==='holding')" :timing="selection" :day="day" :portfolio="source==='portfolio'" :breakout="source==='breakout'"/>
        <div v-if="latestCoil && source!=='portfolio' && (!tab || tab==='entry')" class="coil-note">
          <h3>缩量回踩 <small>{{ latestCoil.day===day ? '当日观察' : '历史观察' }} · {{ latestCoil.day }}</small></h3>
          <p>较前五日最高收盘 {{ latestCoil.high.toFixed(2) }} 元回落 {{ (latestCoil.draw*100).toFixed(2) }}%，成交量为前五日均量的 {{ latestCoil.ratio.toFixed(2) }} 倍。</p>
          <p>此前十日有 {{ latestCoil.active }} 天涨幅至少 3% 且成交额过亿。仅观察，不触发买入。</p>
          <button v-if="source==='timing'" @click="source='breakout'">查看近 20 日回踩标记（{{ report.coils?.length }}）</button>
          <small v-else>近 20 日出现过回踩的日期　{{ report.coils?.map(item=>item.day.slice(5)).join('、') }}</small>
        </div>
        <button v-if="source==='timing' && latestBreakout && (!tab || tab==='entry' || tab==='holding')" class="breakout-link" @click="source='breakout'">
          <span><b>放量突破</b> {{ latestBreakout.day }}</span>
          <span>查看模拟买卖 ›</span>
        </button>
        <div v-if="source==='timing' && entry && (!tab || tab==='entry')" aria-label="短线买点预判" role="region">
          <h3><Crosshair :size="18"/>{{ selection ? "五日突破参考" : "短线买点预判" }}</h3>
          <p class="verdict" :class="{pause:entry.pause}">{{ entry.pause ? '暂缓观察' : '等待收盘突破' }}</p>
          <template v-if="entry.pause">
            <p class="reason">{{ entry.pause }}。{{ trend?.extended.length ? trend.extended.join('，')+'。' : '暂不给出突破价。' }}</p>
          </template>
          <template v-else>
            <dl class="prices">
              <div><dt>突破价</dt><dd>{{ entry.trigger.toFixed(2) }}</dd></div>
              <div><dt>距突破</dt><dd>{{ entry.gap.toFixed(2) }}%</dd></div>
              <div><dt>失效线</dt><dd>{{ entry.invalid.toFixed(2) }}</dd></div>
            </dl>
            <p>突破价为近 5 日最高收盘加一分，3 个交易日内收盘达到才确认。先收盘跌破失效线或到期未确认，本次观察结束。</p>
            <template v-if="entry.rates.length">
              <div class="rate-title"><b>历史突破确认率</b><span>相似 / 全部</span></div>
              <div class="rate" v-for="rate in entry.rates" :key="rate.days" :title="rate.hits+' / '+report.samples+' 次'">
                <span>{{ rate.days===1?'次日':rate.days+' 日内' }}</span>
                <progress :value="rate.percent" max="100" :aria-label="rate.days+'日内累计确认率'"/>
                <span><b>{{ rate.percent.toFixed(1) }}%</b> / {{ rate.baseline.toFixed(1) }}%</span>
              </div>
              <p v-if="thirdDay && thirdDay.percent < thirdDay.baseline" class="below">3 日内确认率低于对照 {{ (thirdDay.baseline-thirdDay.percent).toFixed(1) }} 个百分点。</p>
              <p>同股 {{ report.samples }} 个相似样本的累计比例，不代表盈利概率。</p>
            </template>
            <p v-else>相似样本不足 20 次，暂不估计确认比例。</p>
          </template>
        </div>
        <div v-else-if="tab==='entry' && source==='timing'">当前数据不足以判断买点。</div>
        <div v-if="tab==='holding'">
          <h3><ShieldCheck :size="18"/>持有与退出</h3>
          <p class="verdict" :class="{pause:report.weak}">{{ holding }}</p>
          <p v-if="basis && price" class="pnl">成本 {{ basis.toFixed(2) }} 元，{{ snapshot ? "按最新价" : "收盘" }}浮动 <b :class="tone((price-basis)/basis)">{{ percent((price/basis-1)*100) }}</b>，未扣卖出费用。</p>
          <p v-if="source==='portfolio'">智能止盈按买入日为第 0 日，第 5 日收盘到期。第 4 日浮盈达到 4% 且增益与方向评分均为正，延至第 8 日。收盘亏损达到 3%，或盈利峰值达到 6% 后回撤达到 3%，次日开盘尝试退出。仅新自动持仓联动退出，旧仓手动卖出。</p>
          <p v-else>收盘跌破前五日低点 <b>{{ report.support.toFixed(2) }} 元</b>，或连续两日低于 5 日线时复核退出。建仓后第 1 至 3 个交易日逐日检查。</p>
          <dl v-if="trend" class="metrics">
            <div><dt>5 日涨幅</dt><dd :class="tone(trend.r5)">{{ percent(trend.r5) }}</dd></div>
            <div><dt>20 日涨幅</dt><dd :class="tone(trend.r20)">{{ percent(trend.r20) }}</dd></div>
            <div><dt>前 20 日收盘高点</dt><dd>{{ trend.pressure.toFixed(2) }}</dd></div>
            <div><dt>较前 5 日均量</dt><dd>{{ trend.volume.toFixed(2) }} 倍</dd></div>
          </dl>
          <p v-if="report.adjusted?.length">{{ report.adjusted.join('、') }} 除权，短线指标按参考昨收衔接，K 线与图中均线保留原价。</p>
        </div>
        <div v-if="tab==='technical'" role="region" aria-label="技术指标" class="technicals">
          <h3><Activity :size="18"/>技术指标 <small>{{ report.day }} 收盘</small></h3>
          <TechnicalReadings v-if="indicators" :values="indicators"/>
          <p v-else>连续有效日线不足 60 根，暂不计算 KDJ 和 MACD。</p>
        </div>
      </template>
    </section>
    <section v-if="report && tab==='similar'" class="history">
      <h3><ChartNoAxesCombined :size="18"/>{{ report.name || name || code }} · 历史相似走势</h3>
      <OutlookHistory class="outlook-detail" :report="report" :snapshot="snapshot"/>
    </section>
  </div>
</template>

<style scoped>
.macd-phase { display:flex; gap:8px 16px; flex-wrap:wrap; margin:10px 18px; color:var(--text); font-size:13px }
.macd-phase small { color:var(--muted); font-size:12px }
.workspace { display:grid; grid-template-columns:minmax(0,1fr) clamp(326px,29%,402px); gap:16px; align-items:start }
.tape,dl,dl div,.rate-title,.rate,h3 { display:flex; align-items:center }
.tape { flex-wrap:wrap; gap:12px 24px; padding:16px 20px; border-bottom:1px solid var(--border) }
.identity h2 { font-size:21px }
.identity span,dt,.rate-title span { color:var(--muted); font-size:12px }
.last { display:grid; font-size:14px; line-height:1.25 }
.last strong { font-size:26px; letter-spacing:-.5px }
dl,dd,h3 { margin:0 }
dl { gap:12px; justify-content:space-between }
.tape dl { flex:1; min-width:min(252px,100%); max-width:450px; margin-left:auto }
dl div { flex-direction:column; align-items:start; gap:4px }
dd { font-weight:600 }
.market-view :deep(.canvas) { height:clamp(320px,42vh,510px) }
.warning { padding:10px 20px; color:var(--amber) }
.breakout-link { display:flex; width:calc(100% - 36px); flex-wrap:wrap; gap:6px; align-items:center; justify-content:space-between; margin:0 18px 18px; padding:10px 12px; font-size:13px; border:1px solid var(--border); border-radius:7px; color:var(--accent); background:var(--soft); cursor:pointer }
.breakout-link:hover,.breakout-link:focus-visible { border-color:var(--accent) }
.breakout-link b { margin-right:5px }
.review > div { padding:18px 20px; font-size:13px }
.coil-note small { color:var(--muted); font-weight:400; font-size:12px }
.coil-note p { margin:8px 0; line-height:1.6 }
.coil-note button { border:1px solid var(--border); border-radius:6px; color:var(--accent); background:var(--panel); padding:6px 10px; cursor:pointer }
.coil-note button:hover { border-color:var(--accent) }
.review > div+div { border-top:1px solid var(--border) }
h3 { gap:8px; font-size:16px }
h3 svg { color:var(--accent) }
.review p,.history p { color:var(--muted); line-height:1.7; margin-top:10px; font-size:13px }
.review .asof { padding:0 20px; font-size:12px }
.review .verdict { color:var(--accent); font-size:17px; font-weight:600; margin-top:12px }
.review .pause { color:var(--amber) }
.prices { padding:10px 0 4px }
.prices dd { font-size:19px }
.rate-title,.rate,.metrics div { justify-content:space-between }
.rate-title { margin:18px 0 10px }
.rate { font-size:12px; color:var(--muted); gap:10px; margin:7px 0 }
.rate span:first-child { width:42px }
.rate span:last-child { min-width:102px; text-align:right }
.rate b,.review p b:not(.up,.down) { color:var(--ink) }
progress { flex:1; min-width:20px; width:0; height:6px; border:none; border-radius:6px; overflow:hidden; background:var(--grid) }
progress::-webkit-progress-bar { background:var(--grid) }
progress::-webkit-progress-value { background:var(--accent); border-radius:6px }
.review .below { color:var(--amber); margin-top:8px }
.metrics { display:grid; justify-content:stretch; gap:8px; margin-top:16px }
.metrics div { flex-direction:row; align-items:center }
.metrics dt { font-size:13px }
.technicals { font-variant-numeric:tabular-nums }
.technicals small { color:var(--muted); font-size:12px; font-weight:400; margin-left:auto }
.history { grid-column:1/-1 }
.history h3 { padding:16px 20px }
.outlook-detail { margin:0 18px 16px }
@media(max-width:1080px) { .workspace { grid-template-columns:minmax(0,1fr) } }
@media(max-width:600px) {
  .tape { padding:12px 14px; justify-content:space-between }
  .tape dl { flex-basis:100% }
  .market-view :deep(.canvas) { height:298px }
  .breakout-link { display:flex; width:calc(100% - 36px); flex-wrap:wrap; gap:6px; align-items:center; justify-content:space-between; margin:0 18px 18px; padding:10px 12px; font-size:13px; border:1px solid var(--border); border-radius:7px; color:var(--accent); background:var(--soft); cursor:pointer }
.breakout-link:hover,.breakout-link:focus-visible { border-color:var(--accent) }
.breakout-link b { margin-right:5px }
.review > div { padding:16px }
}
</style>
