<script setup lang="ts">
/** 保留 Vue 表单值类型，展示与键盘选择统一由站内列表负责。 */
import { nextTick, onBeforeUnmount, onMounted, onUpdated, ref, shallowRef, useId } from 'vue'
import { Check, ChevronDown } from 'lucide-vue-next'

const source = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const list = ref<HTMLElement>()
const id = useId()
// 顶层弹窗之外的元素不可交互，下拉层随触发按钮挂到最近的弹窗。
const target = shallowRef<HTMLElement | string>('body')
const title = ref('')
const label = ref('')
const disabled = ref(false)
const open = ref(false)
const current = ref(-1)
const active = ref(-1)
const options = ref<{text:string, disabled:boolean, group:string}[]>([])
const style = ref<Record<string,string>>({})

function control() {
  return source.value?.querySelector('select')
}
function sync() {
  const field = control()
  if (!field) return
  current.value = field.selectedIndex
  title.value = field.selectedOptions[0]?.label ?? '请选择'
  label.value = field.getAttribute('aria-label') || '选择条件'
  disabled.value = field.disabled || !field.options.length
  if (disabled.value) hide()
}
function hide() {
  open.value = false
}
function outside(event: Event) {
  if (event.target instanceof Node && !trigger.value?.contains(event.target) && !list.value?.contains(event.target)) hide()
}
function reveal() {
  nextTick(() => list.value?.querySelector('[data-active="true"]')?.scrollIntoView?.({block:'nearest'}))
}
function toggle() {
  if (open.value) return hide()
  const field = control()
  if (!field || !trigger.value) return
  options.value = Array.from(field.options, item => ({
    text:item.label, disabled:item.disabled, group:item.closest('optgroup')?.label ?? ''
  }))
  target.value = trigger.value.closest('dialog') ?? 'body'
  const rect = trigger.value.getBoundingClientRect()
  const up = innerHeight - rect.bottom < 265 && rect.top > innerHeight - rect.bottom
  const minimum = label.value==='每页条数' ? 120 : 185
  const width = Math.min(innerWidth-20, Math.max(rect.width+32, minimum))
  style.value = {
    width:width+'px', left:Math.max(10, Math.min(rect.left,innerWidth-width-10))+'px',
    maxHeight:Math.max(80, Math.min(340,(up ? rect.top : innerHeight-rect.bottom)-18))+'px',
    [up?'bottom':'top']:(up ? innerHeight-rect.top+6 : rect.bottom+6)+'px'
  }
  active.value = current.value
  open.value = true
  reveal()
}
function pick(index:number) {
  const field = control()
  if (!field || !field.options[index] || field.options[index].disabled) return
  hide()
  trigger.value?.focus()
  field.selectedIndex = index
  field.dispatchEvent(new Event('change', {bubbles:true}))
  nextTick(sync)
}
function move(step:number) {
  if (!open.value) return toggle()
  const size = options.value.length
  for (let offset=1; offset<=size; offset++) {
    const index = (active.value + size + offset*step) % size
    if (!options.value[index].disabled) {
      active.value = index
      reveal()
      return
    }
  }
}
function escape(event: KeyboardEvent) {
  if (!open.value) return
  event.preventDefault()
  event.stopPropagation()
  hide()
}
function onScroll(event:Event) {
  if (event.target!==list.value) hide()
}
onMounted(() => {
  sync()
  document.addEventListener('pointerdown', outside, true)
  window.addEventListener('scroll', onScroll, true)
  window.addEventListener('resize', hide)
})
onUpdated(sync)
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', outside, true)
  window.removeEventListener('scroll', onScroll, true)
  window.removeEventListener('resize', hide)
})
</script>

<template>
  <span class="choice-field">
    <span ref="source" hidden inert><slot/></span>
    <button type="button" ref="trigger" role="combobox" :aria-label="label" :aria-expanded="open"
      :aria-controls="open?id:undefined" :aria-activedescendant="open?id+'-'+active:undefined"
      :disabled="disabled" class="choice-trigger" @click="toggle" @keydown.esc="escape"
      @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)" @keydown.tab="hide"
      @keydown.enter.prevent="open?pick(active):toggle()" @keydown.space.prevent="open?pick(active):toggle()">
      <span>{{ title }}</span><ChevronDown :size="15"/>
    </button>
    <Teleport :to="target">
      <div v-if="open" ref="list" :id="id" role="listbox" :aria-label="label" class="choice-list" :style="style">
        <template v-for="(option,i) in options" :key="i">
          <small v-if="option.group && option.group!==options[i-1]?.group">{{ option.group }}</small>
          <button type="button" role="option" tabindex="-1" :id="id+'-'+i" :disabled="option.disabled"
            :data-active="active===i" :aria-selected="current===i" @pointermove="active=i"
            @mousedown.prevent @click="pick(i)">
            {{ option.text }}<Check v-if="i===current" :size="15"/>
          </button>
        </template>
      </div>
    </Teleport>
  </span>
</template>

<style scoped>
.choice-field { display:inline-flex; min-width:0; max-width:100%; vertical-align:middle }
.choice-field [hidden] { display:none!important }
.choice-field button.choice-trigger {
  width:100%; min-width:0; height:36px; padding:0 10px 0 12px; display:inline-flex; align-items:center;
  justify-content:space-between; gap:12px; font-size:14px; font-weight:500; color:var(--ink); line-height:1.3;
  border:1px solid var(--border); background:var(--panel); border-radius:8px; white-space:nowrap
}
.choice-trigger span { text-overflow:ellipsis; overflow:hidden }
.choice-trigger svg { flex:none; color:var(--muted); transition:transform .16s }
.choice-trigger[aria-expanded=true] svg { transform:rotate(180deg); color:var(--accent) }
.choice-field button.choice-trigger:is(:hover,[aria-expanded=true]) { border-color:var(--accent); box-shadow:0 0 0 3px var(--soft) }
.pagination .choice-field button.choice-trigger { height:30px; font-size:12px; padding:0 7px; gap:6px }
.choice-list { position:fixed; z-index:200; padding:5px; border-radius:10px; background:var(--panel);
  border:1px solid var(--border); box-shadow:0 8px 30px #10244b22; overflow:auto; overscroll-behavior:contain }
.choice-list button { display:flex; width:100%; justify-content:space-between; align-items:center; gap:6px;
  padding:9px 10px; font-size:14px; line-height:1.35; color:var(--nav); border-radius:6px; text-align:left }
.choice-list button svg { flex:none }
.choice-list button[data-active=true] { background:var(--tint) }
.choice-list button[aria-selected=true] { background:var(--soft); color:var(--accent); font-weight:600 }
.choice-list small { display:block; font-size:12px; color:var(--muted); padding:7px 10px }
</style>
