<script setup lang="ts">
/** 共用站内确认框，默认聚焦取消，离开页面时放弃操作。 */
import { nextTick, onBeforeUnmount, ref } from 'vue'
import { CircleAlert, X } from 'lucide-vue-next'
interface Choice {title:string,description:string,action:string,danger?:boolean}
const dialog=ref<HTMLDialogElement>()
const choice=ref<Choice>()
let resolveChoice:((value:boolean)=>void)|undefined
function finish(value=false){
  dialog.value?.close?.()
  resolveChoice?.(value)
  resolveChoice=undefined
  choice.value=undefined
}
function ask(options:Choice){
  if(resolveChoice) return Promise.resolve(false)
  choice.value=options
  return new Promise<boolean>(resolve=>{
    resolveChoice=resolve
    nextTick(()=>dialog.value?.showModal?.())
  })
}
onBeforeUnmount(()=>finish())
defineExpose({ask})
</script>
<template>
  <dialog v-if="choice" ref="dialog" class="confirm-box" :class="{danger:choice.danger}"
    :aria-label="choice.title" aria-describedby="decision-help"
    @cancel.prevent="finish()" @click.self="finish()">
    <div class="body">
      <h2><CircleAlert :size="21"/>{{ choice.title }}
        <button type="button" aria-label="关闭确认框" @click="finish()"><X :size="19"/></button>
      </h2>
      <p id="decision-help">{{ choice.description }}</p>
      <div class="actions">
        <button type="button" autofocus class="cancel" @click="finish()">取消</button>
        <button type="button" class="primary approve" @click="finish(true)">{{ choice.action }}</button>
      </div>
    </div>
  </dialog>
</template>
<style scoped>
.confirm-box { padding:0; margin:auto; width:min(430px,92vw); background:var(--panel); color:var(--ink); border:1px solid var(--border); border-radius:14px; box-shadow:0 18px 70px #0c21452b }
.confirm-box[open] { animation:enter .16s ease-out }
.confirm-box::backdrop { background:#101f3e55; backdrop-filter:blur(2px) }
.body { padding:22px }
h2>svg { color:var(--accent) }
.danger h2>svg { color:var(--red) }
h2 button { margin-left:auto; color:var(--muted); padding:4px }
p { margin:14px 0 22px; color:var(--nav); line-height:1.8 }
.actions { justify-content:flex-end; gap:10px }
.danger .actions .approve,.danger .actions .approve:hover { background:#c92f48; border-color:#c92f48 }
@keyframes enter { from { opacity:0;transform:translateY(6px) } }
@media(prefers-reduced-motion:reduce){.confirm-box[open]{animation:none}}
</style>
