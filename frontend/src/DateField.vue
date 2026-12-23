<script setup lang="ts">
/** 日期按本地日历构造，保留表单键盘输入、范围与原有交易日校验。 */
import { computed, ref } from 'vue'
import { ChevronLeft, ChevronRight, X } from 'lucide-vue-next'
defineOptions({inheritAttrs:false})
const props=defineProps<{min?:string,max?:string,days?:string[]}>()
const value=defineModel<string>({required:true})
const dialog=ref<HTMLDialogElement>()
const month=ref(new Date())
function stamp(day:Date){
  return [day.getFullYear(),String(day.getMonth()+1).padStart(2,'0'),String(day.getDate()).padStart(2,'0')].join('-')
}
function show(){
  let initial=value.value||props.max||stamp(new Date())
  if(props.min && initial < props.min) initial=props.min
  if(props.max && initial > props.max) initial=props.max
  month.value=new Date(Number(initial.slice(0,4)),Number(initial.slice(5,7))-1,1)
  dialog.value?.showModal()
}
function shift(amount:number){
  return new Date(month.value.getFullYear(),month.value.getMonth()+amount,1)
}
const cells=computed(()=>{
  const first=(month.value.getDay()+6)%7
  const end=new Date(month.value.getFullYear(),month.value.getMonth()+1,0).getDate()
  return Array.from({length:end+first},(_,i)=>{
    if(i<first) return null
    const day=i-first+1
    const date=stamp(new Date(month.value.getFullYear(),month.value.getMonth(),day))
    const disabled=!!((props.min&&date<props.min)||(props.max&&date>props.max)||(props.days&&!props.days.includes(date)))
    return {day,date,disabled}
  })
})
function select(day:string){
  value.value=day
  dialog.value?.close()
}
</script>
<template>
  <input v-bind="$attrs" class="date-input" type="date" v-model="value" :min="min" :max="max"
    aria-haspopup="dialog" @click.prevent="show" @keydown.enter.prevent="show" @keydown.space.prevent="show"
    @keydown.alt.down.prevent="show" @keydown.f4.prevent="show"/>
  <Teleport to="body">
    <dialog ref="dialog" class="calendar" aria-label="选择日期" @click.self="dialog?.close()">
      <div>
        <div class="month">
          <button type="button" aria-label="上一年" :disabled="!!min&&stamp(shift(-12)).slice(0,7)<min.slice(0,7)" @click="month=shift(-12)">«</button>
          <button type="button" aria-label="上个月" :disabled="!!min&&stamp(shift(-1)).slice(0,7)<min.slice(0,7)" @click="month=shift(-1)"><ChevronLeft :size="16"/></button>
          <b>{{ month.getFullYear() }} 年 {{ month.getMonth()+1 }} 月</b>
          <button type="button" aria-label="下个月" :disabled="!!max&&stamp(shift(1)).slice(0,7)>max.slice(0,7)" @click="month=shift(1)"><ChevronRight :size="16"/></button>
          <button type="button" aria-label="下一年" :disabled="!!max&&stamp(shift(12)).slice(0,7)>max.slice(0,7)" @click="month=shift(12)">»</button>
          <button type="button" aria-label="关闭日历" @click="dialog?.close()"><X :size="16"/></button>
        </div>
        <div class="dates">
          <span v-for="d in '一二三四五六日'" :key="d">{{ d }}</span>
          <template v-for="(cell,i) in cells" :key="i">
            <button v-if="cell" type="button" :disabled="cell.disabled" :aria-label="cell.date"
              :aria-pressed="cell.date===value" @click="select(cell.date)">{{ cell.day }}</button>
            <span v-else/>
          </template>
        </div>
      </div>
    </dialog>
  </Teleport>
</template>
<style scoped>
.date-input { cursor:pointer; appearance:none }
.date-input::-webkit-calendar-picker-indicator { display:none }
.calendar { padding:16px; width:min(355px,95vw); margin:auto; background:var(--panel); color:var(--ink); border:1px solid var(--border); border-radius:14px; box-shadow:0 16px 60px #10244b29 }
.calendar::backdrop { background:#10244b44; backdrop-filter:blur(2px) }
.month { display:flex; align-items:center; gap:2px; margin-bottom:12px }
.month b { flex:1; text-align:center }
.month button { width:28px; height:30px; font-size:17px }
.dates { display:grid; grid-template-columns:repeat(7,1fr); gap:3px; text-align:center }
.dates span { font-size:12px; color:var(--muted); padding:5px 0 }
.dates button { height:36px }
button { border-radius:7px }
button:disabled { opacity:.28 }
button:enabled:hover { background:var(--soft); color:var(--accent) }
button[aria-pressed=true] { background:var(--button); color:white }
</style>
