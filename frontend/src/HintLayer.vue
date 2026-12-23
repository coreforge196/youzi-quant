<script setup lang="ts">
/** 全站共享浮层，避免表头、分页和图表提示被滚动区域裁剪。 */
import { onMounted, onUnmounted, ref } from 'vue'

const text = ref('')
const position = ref({ left: '0px', top: '0px' })
let timer: number | undefined
let anchor: HTMLElement | null = null
function hide() {
  clearTimeout(timer)
  text.value = ''
  anchor = null
}
function show(event: Event) {
  const target = event.target
  if (!(target instanceof Element)) return
  const element = target.closest<HTMLElement>('[data-hint]')
  if (!element || element === anchor) return
  hide()
  anchor = element
  timer = window.setTimeout(() => {
    if (!element.isConnected || !element.dataset.hint) return
    const rect = element.getBoundingClientRect()
    const half = Math.min(140, innerWidth / 2 - 10)
    const left = Math.max(half + 10, Math.min(innerWidth - half - 10, rect.left + rect.width / 2))
    position.value = { left: left + 'px', top: (rect.top >= 90 ? rect.top - 8 : rect.bottom + 8) + 'px' }
    above.value = rect.top >= 90
    text.value = element.dataset.hint
  }, 400)
}
const above = ref(false)
function leave(event: Event) {
  if (event instanceof MouseEvent && event.relatedTarget instanceof Node && anchor?.contains(event.relatedTarget)) return
  hide()
}
const listeners = { mouseover: show, mouseout: leave, focusin: show, focusout: hide,
  pointerdown: hide, keydown: hide, scroll: hide, resize: hide, hashchange: hide }
onMounted(() => {
  for (const [event, handler] of Object.entries(listeners)) window.addEventListener(event, handler, true)
})
onUnmounted(() => {
  hide()
  for (const [event, handler] of Object.entries(listeners)) window.removeEventListener(event, handler, true)
})
</script>

<template>
  <div v-if="text" class="hint-layer" :class="{ above }" :style="position" role="tooltip">{{ text }}</div>
</template>

<style scoped>
.hint-layer {
  position:fixed; z-index:100; pointer-events:none; max-width:min(280px,100vw - 20px);
  transform:translateX(-50%); border-radius:7px; padding:7px 11px; font-size:13px;
  background:var(--ink); color:var(--panel); line-height:1.6; box-shadow:0 4px 16px #10244b22
}
.hint-layer.above { transform:translate(-50%,-100%) }
</style>
