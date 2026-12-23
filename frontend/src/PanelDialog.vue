<script setup lang="ts">
/** 站内表单和详情弹窗，挂载时打开，关闭由父级撤下，焦点回到原按钮。 */
import { computed, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { X } from 'lucide-vue-next'

const props = withDefaults(defineProps<{
  /** 弹窗的可见标题及无障碍名称。 */
  title: string
  /** 桌面最大宽度，窄屏自动适配。 */
  width?: number
  /** 提交中禁止重复取消。 */
  busy?: boolean
}>(), { width: 560 })
const emit = defineEmits<{ close: [] }>()
const titleId = useId()
const panel = ref<HTMLDialogElement>()
const size = computed(() => props.width + 'px')
function dismiss() {
  if (!props.busy) emit('close')
}
onMounted(() => panel.value?.showModal?.())
onBeforeUnmount(() => panel.value?.close?.())
</script>

<template>
  <dialog ref="panel" class="panel-dialog" :aria-labelledby="titleId" :aria-busy="busy"
    @cancel.prevent="dismiss" @click.self="dismiss">
    <div class="dialog-shell">
      <div class="dialog-title">
        <h2 :id="titleId">{{ title }}</h2>
        <button type="button" aria-label="关闭弹窗" :disabled="busy" @click="dismiss"><X :size="19"/></button>
      </div>
      <div class="dialog-content"><slot/></div>
      <div v-if="$slots.footer" class="dialog-footer"><slot name="footer"/></div>
    </div>
  </dialog>
</template>

<style scoped>
.panel-dialog {
  margin:auto; padding:0; border:0; border-radius:13px; background:var(--panel); color:var(--ink);
  width:min(v-bind(size), 94vw); max-width:none; max-height:none; overflow:visible;
  box-shadow:0 15px 64px #0b1b3838, 0 0 0 1px var(--border)
}
.panel-dialog::backdrop { background:#101f3e59; backdrop-filter:blur(2px) }
.dialog-shell { display:flex; flex-direction:column; max-height:90dvh; overflow:hidden; border-radius:inherit }
.dialog-title, .dialog-footer { display:flex; gap:10px; align-items:center; padding:14px 22px }
.dialog-title { justify-content:space-between; border-bottom:1px solid var(--grid) }
.dialog-title h2 { line-height:1.5; overflow-wrap:anywhere }
.dialog-title button {
  flex:none; width:32px; height:32px; color:var(--muted); background:transparent; border:0; padding:0; border-radius:7px
}
.dialog-title button:hover { background:var(--soft); color:var(--accent) }
.dialog-content { min-height:0; padding:22px; overflow:auto; overscroll-behavior:contain }
.dialog-footer { justify-content:flex-end; flex-wrap:wrap; border-top:1px solid var(--grid) }
@media(max-width:520px) {
  .dialog-title, .dialog-footer { padding:10px 15px }
  .dialog-content { padding:15px }
}
@media(prefers-reduced-motion:no-preference) {
  .panel-dialog[open] { animation:appear .14s ease-out }
  @keyframes appear { from { opacity:0 } }
}
</style>
