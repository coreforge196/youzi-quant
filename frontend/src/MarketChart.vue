<script setup lang="ts">
/** 同步十字光标、均线和成交量，旧快照只显示收盘曲线。 */
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { CandlestickChart, LineChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, AxisPointerComponent, MarkAreaComponent, MarkLineComponent, MarkPointComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { ChartCandlestick as CandleIcon, ChartLine, ChartNoAxesCombined } from 'lucide-vue-next'
import { useLiveCandle, type LiveCandle } from '@/useLiveCandle'
import { eventDetail, eventLabel, netText, observing, summary } from '@/timing'
import type { Coil, Timing } from '@/useOutlook'
import { pattern, transitions } from '@/patterns'
import { describeTrend } from '@/trend'
import { api, candleTone, mean, type Bar } from '@/market'

use([CandlestickChart, LineChart, BarChart, GridComponent, TooltipComponent, AxisPointerComponent, MarkAreaComponent, MarkLineComponent, MarkPointComponent, CanvasRenderer])
/** 选股批次和六位证券代码共同定位当时的日线。 */
const props = defineProps<{ batch: string, code: string, day?: string, live?: boolean, timing?:Timing, coils?:Coil[], breakoutAvailable?:boolean, replay?: { day:string, caps:string[], exit?:string|null } }>()
const emit = defineEmits<{ latest:[bar?:Bar], snapshot:[quote?:LiveCandle], verified:[] }>()
const source = defineModel<'timing'|'portfolio'|'breakout'>('source')
const showPoints = ref(true)
const markers = ref(false)
const host = ref<HTMLDivElement>()
const error = ref('')
const period = ref(props.replay ? 20 : 60)
const confirmed = ref<Bar[]>([])
const {snapshot,message}=useLiveCandle(props,confirmed,()=>emit('verified'))
const data = computed(()=>snapshot.value ? [...confirmed.value,snapshot.value.bar] : confirmed.value)
watch(snapshot,value=>emit('snapshot',value))
const periods = [20, 60, 90]
const mode = ref<'candle' | 'close'>('candle')
const candlesAvailable = computed(() => data.value.length > 0 && data.value.every(bar => bar.length >= 6))
const visiblePattern = ref(true)
const shape = computed(() => pattern(data.value.map(row => row[1]), Boolean(snapshot.value)))
const analysis = computed(() => describeTrend(data.value, period.value))
const hidden = ref<number[]>([])

const points = computed(() => {
  const visible = new Set(data.value.slice(-period.value).map(bar=>bar[0]))
  return props.timing?.events.filter(e=>e.price!=null && visible.has(e.day) && e.day!==snapshot.value?.bar[0]) ?? []
})
const coils = computed(()=>{
  if (source.value!=='breakout' || !props.coils) return []
  const visible = new Set(data.value.slice(-period.value).map(bar=>bar[0]))
  return props.coils.filter(item=>visible.has(item.day) && item.day!==snapshot.value?.bar[0])
})
const stats = computed(()=>[summary(points.value,false),summary(points.value,true)].filter(Boolean))

function toggleMean(n: number) {
  hidden.value = hidden.value.includes(n) ? hidden.value.filter(day => day !== n) : [...hidden.value, n]
}
let themeObserver: MutationObserver
const averages = [5, 10, 20]
let chart: ECharts
let observer: ResizeObserver
let request = 0

function draw() {
  const bars = data.value.slice(-period.value)
  if (!bars.length) return
  const dates = bars.map(b => b[0])
  const full = candlesAvailable.value
  const style = getComputedStyle(document.documentElement)
  const color = (key: string) => style.getPropertyValue('--' + key).trim()
  const colors = averages.map(n => color('ma' + n))
  const barColor = (b:Bar) => color(candleTone(b[2]!, b[1]))
  const axis = { type: 'category', data: dates, axisTick: {show:false},
    axisLine: {lineStyle:{color:color('border')}}, axisLabel:{color:color('muted'), formatter:(d:string)=>d.slice(5)} }
  const yAxis = { scale:true, splitNumber:4, axisLabel:{color:color('muted')},
    splitLine:{lineStyle:{color:color('grid'),type:'dashed'}} }
  const s = shape.value
  const anchor = (index: number) => dates[dates.length-20+index]
  const offset=data.value.length-bars.length
  const signals=markers.value ? transitions(confirmed.value.map(row=>row[1])).filter(p=>p.index>=offset) : []
  const review=props.replay
  const overlays = review ? {
    markLine:{
      silent:true, symbol:'none', lineStyle:{color:color('accent'),type:'dashed',width:1.5},
      label:{show:true,formatter:'信号日',position:'insideStartTop',color:color('accent')},
      data:dates.includes(review.day)?[{xAxis:review.day}]:[]
    },
    markPoint:{
      symbol:'circle', symbolSize:18, symbolOffset:[0,-12], silent:true,
      label:{show:true,formatter:'板',fontSize:11,color:'#fff'},
      itemStyle:{color:color('red')},
      data:bars.filter(b=>review.caps.includes(b[0])||b[0]===review.exit).map(b=>{
        const exit=b[0]===review.exit
        const cap=review.caps.includes(b[0])
        return {coord:[b[0],b[3]??b[1]],symbolSize:cap && exit?26:18,
          label:{formatter:cap && exit?'板出':exit?'出':'板'},
          itemStyle:{color:color(exit?'accent':'red')}}
      })
    }
  } : s && visiblePattern.value ? {
    markArea: { silent:true, itemStyle:{color:color('accent'), opacity:.055}, data:[[
      {xAxis:anchor(s.start), yAxis:s.support}, {xAxis:anchor(s.end), yAxis:s.pressure}
    ]] },
    markLine: {
      silent:true, symbol:'none', lineStyle:{type:'dashed',color:color('muted')},
      label:{show:false},
      data:[
        [{coord:[anchor(s.start),s.pressure],lineStyle:{color:color('amber')}}, {coord:[anchor(19),s.pressure]}],
        [{coord:[anchor(s.start),s.support],lineStyle:{color:color('ma10')}}, {coord:[anchor(19),s.support]}],
        [{coord:[anchor(0),s.trend[0]],lineStyle:{color:color('accent'),type:'solid',width:2}},
          {coord:[anchor(19),s.trend[1]]}]
      ]
    },
    markPoint: {
      symbol:'circle', symbolSize:17, silent:true, z:12,
      data:signals.map(p=>{
        const buy=p.signal==='买点观察'
        const i=p.index-offset
        const level=full && mode.value==='candle' ? bars[i][buy?4:3] : bars[i][1]
        return {coord:[dates[i],level],symbolOffset:[0,buy ? 13 : -13],
          label:{show:true,formatter:buy?'观':'弱',fontSize:11,color:color('panel')},
          itemStyle:{color:color(buy?'accent':'amber')}}
      })
    }
  } : {}
  const events = showPoints.value && !review ? points.value : []
  const watches = showPoints.value && !review ? coils.value.filter(item=>dates.includes(item.day)) : []
  const trades = events.map(e => {
    // 相邻 K 线共享留白，防止连续两日的选、买标记重叠。
    const i = dates.indexOf(e.day)
    const sell = e.kind === 'sell'
    const adjacent = bars.slice(Math.max(0,i-1),i+2)
    const levels = adjacent.map(bar=>full && mode.value==='candle' ? bar[sell?3:4]! : bar[1])
    const level = sell ? Math.max(...levels) : Math.min(...levels)
    const ink = observing(e)?'muted':e.kind==='buy'?'red':sell?'down':'accent'
    return {
      coord:[e.day,level],symbolOffset:[0,sell ? -15 : e.kind==='signal' ? 40 : 15],
      itemStyle:{color:color(ink)},label:{show:true,formatter:eventLabel(e),color:color('panel'),fontSize:12}
    }
  })
  // 观察标记沿成交量区顶部交错排列，不遮挡价格、卖点或成交量柱。
  const watchLabels = watches.map((item,index)=>({
    coord:[item.day,0], y:full ? '72%' : '5%', symbolSize:16,
    symbolOffset:[0,index%2 ? 8 : -8],
    itemStyle:{color:color('accent')},label:{show:true,formatter:'候',color:color('panel'),fontSize:11}
  }))
  chart.setOption({
    animation:false,
    tooltip:{
      backgroundColor:color('panel'), borderColor:color('border'), textStyle:{color:color('ink')},
      trigger:'axis', renderMode:'richText', confine:true, axisPointer:{type:'cross'},
      formatter: (items: {dataIndex:number}[]) => {
        if (!items.length) return ''
        const index=items[0].dataIndex
        const [date,c,o,h,l,v,a] = bars[index]
        const live=date===snapshot.value?.bar[0]
        const event=signals.find(p=>p.index===index+offset)
        const coil=watches.find(item=>item.day===date)
        const detail=coil ? '\n缩量回踩 · 仅观察\n较前五日最高收盘回落 '+(coil.draw*100).toFixed(2)+'% · 成交量为五日均量的 '+coil.ratio.toFixed(2)+' 倍' : ''
        const details=detail+events.filter(e=>e.day===date).map(e=>
          '\n'+(e.model ?? props.timing?.model)+' · '+eventDetail(e)+' '+e.price?.toFixed(2)+' 元\n'+e.reason
          +(e.net==null?'':'\n单笔扣费后 '+netText(e.net))
          +(e.signal?' · '+e.signal+' 信号':'')+(e.trigger?' · '+e.trigger+' 触发':'')
        ).join('')
        const note=review ? (date===review.day?'\n模型信号日':review.caps.includes(date)?'\n估算收盘涨停':'')
          : visiblePattern.value && event ? '\n'+event.name+' · '+(event.signal==='买点观察'?'观察':'转弱') : ''
        if (!full) return date + '  收 ' + c.toFixed(2) + note + details
        return [date + (live?'  临时':'') + (c===o ? '  平盘' : c>o! ? '  阳线' : '  阴线'), '开 ' + o?.toFixed(2) + (live?'   现 ':'   收 ') + c.toFixed(2),
          '高 ' + h?.toFixed(2) + '   低 ' + l?.toFixed(2),
          '成交量 ' + v?.toLocaleString() + ' 手', '成交额 ' + a?.toFixed(2) + ' 万元'].join('\n')+note+details
      }
    },
    axisPointer:{link:[{xAxisIndex:'all'}]},
    grid:[{left:58,right:26,top:review?36:24,bottom:full?'31%':32},
      {left:58,right:26,top:'75%',bottom:28,show:full,borderColor:color('grid')}],
    xAxis:[{...axis,axisLabel:{...axis.axisLabel,show:!full}}, {...axis,gridIndex:1,show:full}],
    yAxis:[trades.length ? {...yAxis,boundaryGap:["33%","15%"]} : yAxis,{...yAxis,gridIndex:1,show:full,scale:false,splitNumber:2,
      axisLabel:{color:color('muted'),formatter:(n:number)=>n>=10000 ? +(n/10000).toFixed(1)+'万' : n}}],
    series:[
      full && mode.value === 'candle'
        ? {...overlays,type:'candlestick',data:bars.map(b => {
            const ink = barColor(b)
            return {value:[b[2],b[1],b[4],b[3]],
              itemStyle:{color:ink,color0:ink,borderColor:ink,borderColor0:ink,borderColorDoji:ink}}
          })}
        : {...overlays,type:'line',showSymbol:false,data:bars.map(b=>b[1]),
          lineStyle:{width:2,color:color('accent')}, areaStyle:{color:color('accent'),opacity:0.055}},
      ...(full ? [
        {type:'bar',xAxisIndex:1,yAxisIndex:1,barWidth:'60%',
          data:bars.map(b=>({value:b[5],itemStyle:{color:barColor(b),opacity:0.78}}))}
      ] : []),
      ...(trades.length || watchLabels.length ? [{type:'line',data:bars.map(b=>b[1]),showSymbol:false,silent:true,
        lineStyle:{opacity:0},tooltip:{show:false},z:12,
        markPoint:{symbol:'circle',symbolSize:21,silent:true,data:[...trades,...watchLabels]}}] : []),
      ...averages.map((n,i)=>({type:'line',showSymbol:false,lineStyle:{width:1.4,color:colors[i]},
        data:hidden.value.includes(n) ? [] : mean(data.value,n).slice(-bars.length)}))
    ]
  }, true)
}

async function load() {
  const current = ++request
  chart.clear()
  confirmed.value = []
  emit('latest')
  error.value = ''
  try {
    const path = props.day ? 'archive/' + props.code + '/' + props.day : 'chart/' + props.batch + '/' + props.code
    const bars = await api<Bar[]>(path)
    if (current !== request) return
    confirmed.value = bars
    emit('latest',bars.at(-1))
    draw()
  } catch {
    if (current === request) error.value = props.day ? '该代码在截止日前无可用行情，或历史库读取失败' : '日线读取失败，请重新选择股票'
  }
}

onMounted(() => {
  chart = init(host.value!)
  observer = new ResizeObserver(() => chart.resize())
  observer.observe(host.value!)
  themeObserver = new MutationObserver(draw)
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  load()
})
watch(() => [props.batch,props.code,props.day], load)
watch(source,()=>{ showPoints.value=true })
watch([snapshot, period, mode, hidden, visiblePattern, markers, points, coils, showPoints, ()=>props.replay], draw)
onBeforeUnmount(() => {
  request++
  observer.disconnect()
  themeObserver.disconnect()
  chart.dispose()
})
</script>

<template>
  <div class="tools">
    <div class="periods chart-mode" role="group" aria-label="图表样式">
      <button v-if="candlesAvailable" :aria-pressed="mode==='candle'" @click="mode='candle'">
        <CandleIcon :size="15"/>日 K
      </button>
      <button :aria-pressed="!candlesAvailable || mode==='close'" @click="mode='close'">
        <ChartLine :size="15"/>收盘线
      </button>
    </div>
    <div v-if="timing && !replay" class="periods" role="group" aria-label="买卖点来源">
      <button :aria-pressed="source==='portfolio'" @click="source='portfolio'; showPoints=true">逆势补位 · 智能止盈</button>
      <button :aria-pressed="source==='timing'" @click="source='timing'; showPoints=true">技术观察</button>
      <button v-if="breakoutAvailable" :aria-pressed="source==='breakout'" @click="source='breakout'; showPoints=true">突破复盘</button>
    </div>
    <div class="periods">
      <button v-for="n in periods" :key="n" :aria-pressed="period===n" @click="period=n">{{ n }}日</button>
    </div>
  </div>
  <p v-if="snapshot" class="live-note"><b>临时日 K</b> {{ snapshot.bar[0] }} {{ snapshot.time }} · {{ snapshot.source }} · 图中均线与形态随报价变化</p>
  <p v-else-if="message" class="live-note">{{ message }}</p>
  <div class="legend" role="group" aria-label="均线显示">
    <button v-for="n in averages" :key="n" :aria-pressed="!hidden.includes(n)"
      :data-hint="(hidden.includes(n)?'显示':'隐藏') + n + ' 日均线'" @click="toggleMean(n)">
      MA{{ n }} {{ mean(data,n).at(-1)?.toFixed(2) ?? '—' }}
    </button>
    <button v-if="timing && !replay" class="marker-toggle" :aria-pressed="showPoints" @click="showPoints=!showPoints">
      买卖与观察 {{ points.length+coils.length }}
    </button>
    <button v-if="shape && !replay" class="shape-switch" :aria-pressed="visiblePattern" @click="visiblePattern=!visiblePattern">历史形态线</button>
    <button v-if="!replay && shape && visiblePattern" class="marker-toggle" :aria-pressed="markers" @click="markers=!markers">形态提示</button>
  </div>
  <div class="plot">
    <div ref="host" class="canvas" role="img" :aria-label="code+' 历史行情'"></div>
    <small v-if="candlesAvailable">成交量（手）</small>
    <p v-if="!data.length">{{ error || '读取行情中…' }}</p>
  </div>
  <p v-if="timing && !replay && showPoints" class="point-note">
    <span v-if="coils.length"><b>候</b> 缩量回踩，仅观察　</span>
    <span v-if="!points.length && !coils.length">所选区间没有模型信号</span>
    <template v-else>
      <span v-if="points.some(e=>!observing(e))"><b>选</b> 入选　<b class="up">买</b> 模拟买入　<b class="down">卖</b> 模拟卖出　</span>
      <span v-if="source==='breakout'">观 突破确认　入 模拟买入　出 模拟卖出　</span>
      <span v-else-if="points.some(observing)">灰色「观 / 入 / 出」仅跟踪未达标信号　</span>
    </template>
    <span>{{ source==='portfolio'?'单仓回测与冻结信号':'个股独立推演' }}，非账户成交</span>
    <strong v-for="line in stats" :key="line">{{ line }}</strong>
  </p>
  <div v-if="!replay && shape && visiblePattern" class="shape-readout">
    <div><b>{{ shape.name }}</b> · 20 日形态　支撑 {{ shape.support.toFixed(2) }}　压力 {{ shape.pressure.toFixed(2) }}</div>
    <p><template v-if="snapshot">按当前报价暂估，收盘后再确认。{{ shape.reason }}。</template>
      <template v-else>{{ shape.reason }}。<template v-if="batch!=='archive'">{{ shape.scenario }}。</template></template>
    </p>
    <small v-if="markers">观＝收盘形态进入观察，弱＝转弱。仅标记形态切换，未验证盈利能力，不代表成交。</small>
    <small v-else>蓝线拟合过去 20 根收盘价，只描述历史。紫色虚线为支撑，棕色虚线为压力。</small>
  </div>
  <p v-else-if="!replay && !shape && data.length" class="shape-readout">不足 20 根有效收盘价，暂不判断形态。</p>
  <div v-if="analysis && !replay" class="insight">
    <div>
      <h2><ChartNoAxesCombined :size="17"/>{{ snapshot ? "临时走势估算" : "走势分析" }}</h2>
      <small>截至 {{ analysis.day }} · {{ analysis.count }} 根日线 · 未复权</small>
    </div>
    <p>{{ analysis.summary }}</p>
  </div>
</template>

<style scoped>
.point-note { margin:8px 20px; font-size:12px; color:var(--muted); line-height:1.6 }
.point-note strong { display:block; margin-top:4px; color:var(--ink); font-weight:600 }
.point-note b:first-child { color:var(--accent) }
.live-note { margin:8px 20px; color:var(--muted); font-size:12px }
.live-note b { color:var(--accent); margin-right:5px }
.chart-mode button { gap:5px }
.legend .shape-switch { color:var(--accent); margin-left:auto }
.legend .shape-switch::before { background:var(--accent); height:2px }
.legend .marker-toggle { color:var(--accent) }
.legend .marker-toggle::before { display:none }
.legend .marker-toggle[aria-pressed=false] { text-decoration:none; color:var(--muted); opacity:1 }
.shape-readout { padding:6px 20px 14px; font-size:13px; line-height:1.8 }
.shape-readout b { color:var(--accent) }
.shape-readout small { color:var(--muted); font-size:12px }
.legend { flex-wrap:wrap; row-gap:6px; margin:8px 22px 0; font-size:12px }
.legend button { font-weight:600; gap:5px }
.legend button::before { content:''; width:12px; height:2px; border-radius:1px; background:currentColor }
.legend button:nth-child(1) { color:var(--ma5) }
.legend button:nth-child(2) { color:var(--ma10) }
.legend button:nth-child(3) { color:var(--ma20) }
.legend button[aria-pressed=false] { color:var(--muted); opacity:.6; text-decoration:line-through }
.insight { padding:13px 22px 16px; background:var(--tint); border-top:1px solid var(--border) }
.insight > div { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px }
.insight h2 { font-size:15px }
.insight svg { color:var(--accent) }
.insight small { color:var(--muted); font-size:12px }
.insight p { font-size:13px; color:var(--ink); line-height:1.8; margin:7px 0 0 }
@media(max-width:1220px) {
  .legend { margin-inline:15px }
  .insight { padding-inline:15px }
}
@media(max-width:650px) {
  .legend { width:auto; column-gap:8px }
  .legend .shape-switch { margin-left:0 }
  .legend button::before { width:8px }
  .periods button { padding-inline:7px }
}
</style>
