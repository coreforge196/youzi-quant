<script setup lang="ts">
/** 保留本次编辑，避免后台状态轮询覆盖输入。放弃后下次从最新计划重新开始。 */
import { computed, ref, useId, watch } from 'vue'
import PanelDialog from '@/PanelDialog.vue'
import SelectField from '@/SelectField.vue'
import { Save } from 'lucide-vue-next'
import { api, type Schedule } from '@/market'

const props = defineProps<{schedule: Schedule, lastCheck?: string | null, running: boolean}>()
const emit = defineEmits<{
  close: []
  saved: [config: Schedule]
  notify: [message: string, failed: boolean]
}>()
const formId = useId()
const draft = ref({ ...props.schedule })
const changed = computed(() => draft.value.enabled !== props.schedule.enabled ||
  draft.value.sync_market !== props.schedule.sync_market ||
  draft.value.run_time !== props.schedule.run_time ||
  draft.value.retry_minutes !== props.schedule.retry_minutes)
const saving = ref(false)
const feedback = ref('')
const failed = ref(false)
const times = Array.from({ length: 24 }, (_, i) =>
  String(18 + Math.floor(i / 4)) + ':' + ['00', '15', '30', '45'][i % 4])
watch(() => props.schedule, (next, previous) => {
  if (draft.value.enabled === previous.enabled && draft.value.sync_market === previous.sync_market && draft.value.run_time === previous.run_time &&
      draft.value.retry_minutes === previous.retry_minutes) draft.value = { ...next }
})
watch(draft, () => { feedback.value = '' }, { deep: true })

async function save() {
  if (saving.value || props.running || !changed.value) return
  saving.value = true
  failed.value = false
  try {
    const config = await api<Schedule>('settings', draft.value)
    emit('saved', config)
    feedback.value = '设置已保存'
  } catch (error) {
    failed.value = true
    feedback.value = String(error)
  } finally {
    emit('notify', feedback.value, failed.value)
    saving.value = false
  }
}
</script>

<template>
  <PanelDialog title="设置时间与重试" :busy="saving" @close="emit('close')">
    <form :id="formId" @submit.prevent="save">
      <label>自动选股总开关
        <input type="checkbox" v-model="draft.enabled" :disabled="saving" role="switch">
      </label>
      <label>归档后更新沪深日线
        <input type="checkbox" v-model="draft.sync_market" :disabled="saving || !draft.enabled" role="switch">
      </label>
      <label>正式归档时间（北京时间）
        <SelectField>
          <select aria-label="执行时间" v-model="draft.run_time" :disabled="saving || !draft.enabled">
            <option v-for="time in times" :key="time">{{ time }}</option>
          </select>
        </SelectField>
      </label>
      <label>归档失败重试间隔
        <SelectField>
          <select aria-label="失败重试间隔" v-model.number="draft.retry_minutes" :disabled="saving || !draft.enabled">
            <option v-for="n in [15,30,60,120]" :key="n" :value="n">{{ n }} 分钟</option>
          </select>
        </SelectField>
      </label>
      <div class="schedule-state">
        <div v-if="schedule.enabled">
          <span>上次自动检查</span>
          <time v-if="lastCheck">{{ lastCheck }}</time>
          <span v-else>等待首次检查</span>
        </div>
        <p>后端运行时每 30 秒检查一次，关闭网页不影响执行。后端停止时暂停，重启后补查最近一期。</p>
      </div>
      <span v-if="feedback" role="status" :class="{ up: failed }">{{ feedback }}</span>
      <span v-else-if="running" role="status">当前任务结束后可保存设置。</span>
    </form>
    <template #footer>
      <div class="actions">
        <button type="button" :disabled="saving" @click="emit('close')">取消</button>
        <button type="submit" :form="formId" class="primary" :disabled="!changed || running || saving">
          <Save :size="16"/>{{ saving ? '保存中…' : '保存设置' }}
        </button>
      </div>
    </template>
  </PanelDialog>
</template>

<style scoped>
form { display:grid; gap:6px }
label { display:flex; align-items:center; justify-content:space-between; gap:12px; min-height:44px }
label .choice-field { width:116px; flex-shrink:0 }
input[role=switch] { flex-shrink:0; width:40px; height:23px; appearance:none; border-radius:15px; background:var(--muted); cursor:pointer; padding:3px }
input[role=switch]::before { content:''; display:block; height:17px; width:17px; background:white; border-radius:50%; transition:transform .18s ease }
input[role=switch]:checked { background:var(--button) }
input[role=switch]:checked::before { transform:translateX(17px) }
.schedule-state { background:var(--tint); border-radius:8px; padding:12px 14px; margin:8px 0 0 }
.schedule-state div { display:flex; flex-wrap:wrap; justify-content:space-between; gap:5px; font-size:13px; margin-bottom:5px }
.schedule-state time { font-weight:600; color:var(--accent) }

.schedule-state p { font-size:13px; color:var(--muted); line-height:1.5 }
[role=status] { margin-top:6px; font-size:13px; overflow-wrap:anywhere }
</style>
