<script setup lang="ts">
/** 仅绘制已核验的分时点。累计量比较与快照截止时刻对齐。 */
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, AxisPointerComponent, MarkLineComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { api, candleTone } from '@/market'

use([LineChart, BarChart, GridComponent, TooltipComponent, AxisPointerComponent, MarkLineComponent, CanvasRenderer])
interface Minutes {
  captured:string
  previous:number
  count:number
  ratio:number|null
  points:{time:string,price:number,volume:number|null}[]
}
const props = defineProps<{day:string,code:string,scan:number}>()
const host = ref<HTMLDivElement>()
const data = ref<Minutes>()
const failure = ref('')
let chart:ECharts
let resize:ResizeObserver
let theme:MutationObserver

function draw(){
  if(!data.value || !chart) return
  const {points,previous} = data.value
  const css = getComputedStyle(document.documentElement)
  const color = (key:string)=>css.getPropertyValue('--'+key).trim()
  const labels = points.map(p=>p.time.slice(0,2)+':'+p.time.slice(2))
  const axes = {type:'category', data:labels, axisTick:{show:false},axisLine:{show:false}}
  const vertical = {splitLine:{lineStyle:{color:color('grid')}},axisLabel:{color:color('muted')}}
  chart.setOption({
    animation:false,
    tooltip:{trigger:'axis',renderMode:'richText',confine:true},
    axisPointer:{link:[{xAxisIndex:'all'}]},
    grid:[{left:55,right:24,top:16,height:142},{left:55,right:24,top:197,height:54}],
    xAxis:[{...axes,axisLabel:{color:color('muted'),hideOverlap:true}},
           {...axes,gridIndex:1,axisLabel:{show:false}}],
    yAxis:[{...vertical,scale:true,splitNumber:4,minInterval:0.01,
            axisLabel:{color:color('muted'),formatter:(value:number)=>value.toFixed(2)},
            min:(v:{min:number})=>+(Math.min(previous,v.min)-0.01).toFixed(2),
            max:(v:{max:number})=>+(Math.max(previous,v.max)+0.01).toFixed(2)},
           {...vertical,splitNumber:2,gridIndex:1,axisLabel:{color:color('muted'),formatter:(n:number)=>n>=10000 ? +(n/10000).toFixed(1)+'万' : n}}],
    series:[
      {name:'分时价',type:'line',symbol:'none',lineStyle:{color:color('accent'),width:1.7},
       data:points.map(p=>p.price),
       markLine:{silent:true,symbol:'none',lineStyle:{color:color('muted')},
         label:{show:false},data:[{yAxis:previous}]}},
      {name:'成交量（手）',type:'bar',xAxisIndex:1,yAxisIndex:1,
       data:points.map((p,i)=>({value:p.volume,
         itemStyle:{color:color(candleTone(points[i-1]?.price ?? previous,p.price))}}))}
    ]
  },true)
}
onMounted(()=>{
  chart=init(host.value!)
  resize=new ResizeObserver(()=>chart.resize())
  resize.observe(host.value!)
  theme=new MutationObserver(draw)
  theme.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']})
})
onBeforeUnmount(()=>{ resize.disconnect(); theme.disconnect(); chart.dispose() })
watch(()=>[props.code,props.day,props.scan],async (_,__,onCleanup)=>{
  let stale=false
  onCleanup(()=>{stale=true})
  data.value=undefined
  failure.value=''
  chart?.clear()
  try {
    const result=await api<Minutes>('discovery/'+props.day+'/'+props.code+'/minutes?scan_id='+props.scan)
    if(stale) return
    data.value=result
    draw()
  } catch(e) { if(!stale) failure.value=String(e) }
},{immediate:true})
</script>

<template>
  <div v-if="data" class="caption">
    分时截至 {{ data.points.at(-1)?.time.replace(/(..)(..)/,'$1:$2') }} · 昨收 {{ data.previous.toFixed(2) }} · 成交量（手）
    <strong v-if="data.ratio!=null">同期累计量 {{ data.ratio.toFixed(2) }} 倍（前 {{ data.count }} 日均值）</strong>
    <span v-else>同期量样本不足</span>
  </div>
  <p v-else class="empty">{{ failure || '正在核对分时行情…' }}</p>
  <div ref="host" class="minute-chart" :class="{hidden:!data}" role="img" aria-label="分时价格和成交量"/>
  <div v-if="data?.captured" class="caption">分时首次核验于 {{ data.captured }} · 仅供回看</div>
</template>
<style scoped>
.minute-chart { height:264px }
.hidden { height:1px; visibility:hidden }
.caption { font-size:12px; color:var(--muted); display:flex; flex-wrap:wrap; justify-content:space-between; gap:5px }
strong { color:var(--accent) }
</style>
