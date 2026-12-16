<script setup lang="ts">
/** 同步十字光标、均线和成交量，旧快照只显示收盘曲线。 */
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { CandlestickChart, LineChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, AxisPointerComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { api, mean, type Bar } from '@/market'

use([CandlestickChart, LineChart, BarChart, GridComponent, TooltipComponent, AxisPointerComponent, CanvasRenderer])
/** 选股批次和六位证券代码共同定位当时的日线。 */
const props = defineProps<{ batch: string, code: string, day?: string }>()
const host = ref<HTMLDivElement>()
const error = ref('')
const period = ref(60)
const data = ref<Bar[]>([])
const periods = [20, 60, 90]
const colors = ['#d28a16', '#3972ed', '#9161cf']
const averages = [5, 10, 20]
let chart: ECharts
let observer: ResizeObserver
let request = 0

function draw() {
  const bars = data.value.slice(-period.value)
  if (!bars.length) return
  const dates = bars.map(b => b[0])
  const full = bars[0].length > 2
  const red = '#e64c54'
  const green = '#0ba582'
  const axis = { type: 'category', data: dates, axisTick: {show:false},
    axisLine: {lineStyle:{color:'#dde4ee'}}, axisLabel:{color:'#748398', formatter:(d:string)=>d.slice(5)} }
  const yAxis = { scale:true, splitNumber:4, axisLabel:{color:'#748398'},
    splitLine:{lineStyle:{color:'#edf0f5',type:'dashed'}} }
  chart.setOption({
    animation:false,
    tooltip:{
      trigger:'axis', renderMode:'richText', confine:true, axisPointer:{type:'cross'},
      formatter: (items: {dataIndex:number}[]) => {
        const [date,c,o,h,l,v,a] = bars[items[0].dataIndex]
        if (!full) return date + '  收 ' + c.toFixed(2)
        return [date, '开 ' + o?.toFixed(2) + '   收 ' + c.toFixed(2),
          '高 ' + h?.toFixed(2) + '   低 ' + l?.toFixed(2),
          '成交量 ' + v?.toLocaleString() + ' 手', '成交额 ' + a?.toFixed(2) + ' 万元'].join('\n')
      }
    },
    axisPointer:{link:[{xAxisIndex:'all'}]},
    grid:[{left:58,right:26,top:14,bottom:full?'31%':32},
      {left:58,right:26,top:'75%',bottom:28,show:full}],
    xAxis:[{...axis,axisLabel:{...axis.axisLabel,show:!full}}, {...axis,gridIndex:1,show:full}],
    yAxis:[yAxis,{...yAxis,gridIndex:1,show:full,scale:false,splitNumber:2,
      axisLabel:{color:'#748398',formatter:(n:number)=>n>=10000 ? +(n/10000).toFixed(1)+'万' : n}}],
    series:[
      ...(full ? [
        {type:'candlestick',data:bars.map(b=>[b[2],b[1],b[4],b[3]]),
          itemStyle:{color:red,color0:green,borderColor:red,borderColor0:green}},
        {type:'bar',xAxisIndex:1,yAxisIndex:1,barWidth:'60%',
          data:bars.map(b=>({value:b[5],itemStyle:{color:b[1]>=b[2]! ? red : green,opacity:0.78}}))}
      ] : [{type:'line',showSymbol:false,data:bars.map(b=>b[1])}]),
      ...averages.map((n,i)=>({type:'line',showSymbol:false,lineStyle:{width:1.4,color:colors[i]},
        data:mean(data.value,n).slice(-bars.length)}))
    ]
  }, true)
}

async function load() {
  const current = ++request
  chart.clear()
  data.value = []
  error.value = ''
  try {
    const path = props.day ? 'archive/' + props.code + '/' + props.day : 'chart/' + props.batch + '/' + props.code
    const bars = await api<Bar[]>(path)
    if (current !== request) return
    data.value = bars
    draw()
  } catch {
    if (current === request) error.value = props.day ? '该代码在截止日前无可用行情，或历史库读取失败' : '日线读取失败，请重新选择股票'
  }
}

onMounted(() => {
  chart = init(host.value!)
  observer = new ResizeObserver(() => chart.resize())
  observer.observe(host.value!)
  load()
})
watch(() => [props.batch,props.code,props.day], load)
watch(period, draw)
onBeforeUnmount(() => {
  request++
  observer.disconnect()
  chart.dispose()
})
</script>

<template>
  <div class="tools">
    <div class="legend">
      <strong>{{ batch === 'example' ? '收盘价' : '日 K' }}</strong>
      <span v-for="(n,i) in averages" :key="n" :style="{color: colors[i]}">
        MA{{ n }} {{ mean(data,n).at(-1)?.toFixed(2) ?? '—' }}
      </span>
    </div>
    <div class="periods">
      <button v-for="n in periods" :key="n" :aria-pressed="period===n" @click="period=n">{{ n }}日</button>
    </div>
  </div>
  <div class="plot">
    <div ref="host" class="canvas" role="img" :aria-label="code+' 历史行情'"></div>
    <small v-if="data.length && batch !== 'example'">成交量（手）</small>
    <p v-if="!data.length">{{ error || '读取行情中…' }}</p>
  </div>
</template>
