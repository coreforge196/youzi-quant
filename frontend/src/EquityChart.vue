<script setup lang="ts">
/** 账户扣费后每日净值，保留初始本金参照线。 */
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, MarkLineComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

use([LineChart, GridComponent, TooltipComponent, MarkLineComponent, CanvasRenderer])
const props=defineProps<{days:string[],curve:number[],capital:number}>()
const host=ref<HTMLElement>()
let chart:ECharts
let resize:ResizeObserver
let theme:MutationObserver

function draw(){
  const css=getComputedStyle(document.documentElement)
  const color=(key:string)=>css.getPropertyValue('--'+key).trim()
  chart.setOption({
    animation:false,
    grid:{top:20,left:70,right:30,bottom:38},
    tooltip:{trigger:'axis',renderMode:'richText',confine:true},
    xAxis:{type:'category',data:props.days,boundaryGap:false,axisTick:{show:false},
      axisLabel:{color:color('muted'),hideOverlap:true},axisLine:{show:false}},
    yAxis:{type:'value',scale:true,minInterval:1,splitNumber:5,
      splitLine:{lineStyle:{color:color('grid')}},axisLabel:{color:color('muted')}},
    series:[{name:'账户净值（元）',type:'line',symbol:'none',data:props.curve,
      lineStyle:{color:color('accent'),width:2},
      markLine:{silent:true,symbol:'none',label:{show:false},lineStyle:{color:color('muted')},
        data:[{yAxis:props.capital}]}}]
  },true)
}
onMounted(()=>{
  chart=init(host.value!)
  resize=new ResizeObserver(()=>chart.resize())
  resize.observe(host.value!)
  theme=new MutationObserver(draw)
  theme.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']})
  draw()
})
watch(()=>[props.curve,props.capital],draw)
onBeforeUnmount(()=>{resize.disconnect();theme.disconnect();chart.dispose()})
</script>
<template><div ref="host" class="equity" role="img" aria-label="每日账户净值，虚线为初始本金"></div></template>
<style scoped>.equity { height:270px; width:100% }</style>
