<script setup lang="ts">
/** 短暂的操作反馈，完成记录仍可在运行日志查阅。 */
import { onBeforeUnmount, ref } from 'vue'
import { CircleAlert, CircleCheck, Info, X } from 'lucide-vue-next'

const icons = { success: CircleCheck, error: CircleAlert, info: Info }
type Kind = keyof typeof icons
const notices = ref<{ id: number, message: string, kind: Kind }[]>([])
const timers = new Map<number, number>()
let sequence = 0

function close(id: number) {
  window.clearTimeout(timers.get(id))
  timers.delete(id)
  notices.value = notices.value.filter(item => item.id !== id)
}

function show(message: string, kind: Kind = 'success') {
  const id = ++sequence
  if (notices.value.length >= 3) close(notices.value[0].id)
  notices.value.push({ id, message, kind })
  timers.set(id, window.setTimeout(() => close(id), kind === 'error' ? 7500 : 4000))
}

onBeforeUnmount(() => timers.forEach(timer => window.clearTimeout(timer)))
defineExpose({ show })
</script>

<template>
  <div class="notices" aria-live="polite" aria-relevant="additions">
    <TransitionGroup name="slide">
      <div v-for="item in notices" :key="item.id" class="toast" :class="item.kind">
        <component :is="icons[item.kind]" :size="19"/>
        <span>{{ item.message }}</span>
        <button aria-label="关闭通知" @click="close(item.id)"><X :size="16"/></button>
      </div>
    </TransitionGroup>
  </div>
</template>

<style scoped>
.notices { position:fixed; right:20px; top:20px; z-index:30; width:min(350px,calc(100vw - 40px)); pointer-events:none }
.toast { pointer-events:auto; display:grid; grid-template-columns:auto 1fr auto; align-items:center; gap:12px;
  border:1px solid var(--border); background:var(--panel); box-shadow:0 10px 40px #141a3926; padding:15px;
  border-radius:10px; margin-bottom:10px; overflow-wrap:anywhere }
.toast > svg { color:var(--accent) }
.error > svg { color:var(--red) }
.info > svg { color:var(--muted) }
button { color:var(--muted); padding:5px }
.slide-enter-active, .slide-leave-active, .slide-move { transition:transform .25s ease,opacity .25s ease }
.slide-enter-from, .slide-leave-to { opacity:0; transform:translateX(45px) }
</style>
