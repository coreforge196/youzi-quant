<script setup lang="ts">
/** 维护个人范围、报告和手动操作。 */
import ConfirmDialog from '@/ConfirmDialog.vue'
import PriceSettings from '@/PriceSettings.vue'
import { FileText, Wrench, ArrowUpRight } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { api, jobNames, type PricePlan, type JobKind, type Status } from '@/market'

/** 设置从服务端读取，表单编辑期间不受轮询覆盖。 */
const props = defineProps<{
  hash?: string
  plan?: PricePlan | null
  running: boolean
  hasReport: boolean
  job?: Status['jobs'][number]
}>()
const emit = defineEmits<{
  submit: [kind: JobKind]
  planSaved: [plan: PricePlan]
  logs: []
  notify: [message: string, failed: boolean]
}>()
interface HistoryStatus {
  state:'verified'|'invalid'|'missing'|'partial'|'corrupt'
  size:number
  expected:number
}
const tab = computed(() => {
  const key = new URLSearchParams(props.hash?.split('?')[1]).get('tab')
  return key === 'data' || key === 'reports' ? key : 'range'
})
const confirmation = ref<InstanceType<typeof ConfirmDialog>>()
const history = ref<HistoryStatus>()
const failed = ref(false)
watch([() => props.running, tab], async (_next, _, cleanup) => {
  if (tab.value !== 'data') return
  let stale = false
  cleanup(() => { stale = true })
  try {
    const result = await api<HistoryStatus>('history/status')
    if (!stale) {
      history.value = result
      failed.value = false
    }
  } catch {
    if (!stale) failed.value = true
  }
}, {immediate:true})
const snapshot = computed(() => {
  const file = history.value
  if (failed.value) return {description:'无法读取历史库状态，请刷新后重试。', action:'状态未知', disabled:true}
  if (!file) return {description:'正在检查本机文件…', action:'检查中', disabled:true}
  const total = (file.expected / 1e9).toFixed(2)+' GB'
  switch (file.state) {
    case 'verified': return {description:'已安装 · '+total+' · SHA-256 校验通过。无需重新下载。', action:'重新校验'}
    case 'invalid': return {description:'本机文件校验失败，原文件已保留。请检查来源和文件完整性。', action:'重新校验'}
    case 'partial': return {
      description:'已保存 '+(file.size / 1e6).toFixed(1)+' MB，共 '+total+'。', action:'继续下载',
      download:'将沿用已保存的分片，还需下载约 '+((file.expected - file.size) / 1e6).toFixed(1)+' MB。'
    }
    case 'corrupt': return {
      description:'分片内容校验失败。未修复时将重新下载整库。', action:'重试下载',
      download:'分片校验失败。若分片没有修复，将重新下载整库，约 '+total+'。'
    }
    case 'missing': return {
      description:'尚未安装，首次下载约 '+total+'，支持断点续传。', action:'下载历史库',
      download:'将从 GitHub 下载约 '+total+' 的历史行情，支持断点续传。'
    }
  }
})
const tasks = computed(() => [
  { kind: 'verify', title: 'R 规则离线验证', description: '使用本地样例核对筛选结果和信号日期边界。', action: '离线验证' },
  { kind: 'baseline', title: '研究基线复核', description: '在临时目录重放原研究，逐项比对 9 张参考表。', action: '复核基线' },
  { kind: 'history', title: '历史日线库', ...snapshot.value }
] as const)

/** 下载前说明流量。本地校验和离线复核直接执行。 */
async function submitTask(kind: JobKind) {
  if (props.running || tab.value !== 'data') return
  if (kind === 'history') {
    const file = history.value
    if (!file || failed.value) return
    const detail = snapshot.value.download
    if (detail) {
      const approved = await confirmation.value?.ask({
        title: snapshot.value.action + '？',
        description: detail + '通过 SHA-256 校验后才能用于回测。日常补齐收盘行情请使用日线增量更新。',
        action: '确认下载'
      })
      if (!approved || tab.value !== 'data') return
      if (props.running || file !== history.value || failed.value) {
        emit('notify', '任务或历史库状态已变化，请核对后重试。', true)
        return
      }
    }
  }
  emit('submit', kind)
}
</script>

<template>
  <nav class="workspace-tabs" aria-label="设置视图">
    <a href="#settings" :aria-current="tab==='range'?'page':undefined">选股范围</a>
    <a href="#settings?tab=data" :aria-current="tab==='data'?'page':undefined">数据维护</a>
    <a href="#settings?tab=reports" :aria-current="tab==='reports'?'page':undefined">回调报告</a>
  </nav>
  <div class="settings">
    <div v-show="tab==='range'" class="stack">
      <PriceSettings :key="plan===undefined?'loading':'ready'" :plan="plan" :running="running" @saved="emit('planSaved',$event)"
        @notify="(message,failed) => emit('notify',message,failed)"/>
    </div>
    <div class="stack">
      <section v-if="tab==='reports'">
        <h2><FileText :size="19"/>强势回调报告</h2>
        <p v-if="!hasReport">首次完成选股归档后可查看。</p>
        <div v-else class="reports">
          <a href="/api/v1/report" target="_blank" rel="noopener">查看最新报告<ArrowUpRight :size="16"/></a>
          <a href="/api/v1/report?download=true" download>下载报告与明细</a>
        </div>
      </section>
      <section v-if="tab==='data'">
        <ConfirmDialog ref="confirmation"/>
        <h2><Wrench :size="19"/>数据维护</h2>
        <div v-for="task in tasks" :key="task.kind" class="row">
          <div><strong>{{ task.title }}</strong><p>{{ task.description }}</p></div>
          <div class="actions">
            <button :disabled="running || ('disabled' in task && task.disabled)"
              :aria-haspopup="task.kind === 'history' && snapshot.download ? 'dialog' : undefined"
              @click="submitTask(task.kind)">{{ task.action }}</button>
          </div>
        </div>
        <p>历史库用于回测。日常补齐收盘行情请到 <a href="#quotes?tab=data">个股行情的日线数据页增量更新</a>。盘中模拟使用当日报价。</p>
        <div class="row last">
          <span v-if="job" role="status">{{ jobNames[job.kind] }} · {{ {running:'运行中',success:'已完成',failed:'失败'}[job.state] }}</span>
          <span v-else>尚无操作记录</span>
          <button @click="emit('logs')">运行日志<ArrowUpRight :size="15"/></button>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.settings { max-width:960px; padding-bottom:30px }
.settings > :first-child { max-width:660px }
.reports { display:flex; flex-wrap:wrap; gap:20px }
.stack { display:grid; align-content:start; gap:18px }
section { padding:22px 24px }
h2 { gap:9px; margin-bottom:17px }
h2 svg, a, .last button { color:var(--accent) }
.row { display:flex; align-items:center; justify-content:space-between; gap:16px }
p, .last { color:var(--muted); font-size:13px; line-height:1.75 }
a { display:inline-flex; align-items:center; gap:6px; text-decoration:none }
.row { border-top:1px solid var(--border); padding:18px 0; margin-top:3px }
.row p { margin:5px 0 0 }
.actions button, .last button { white-space:nowrap }
.row button { padding:8px 13px }
.last { padding:14px 0 0 }
.last button { padding:0 }
button:disabled { cursor:not-allowed }
@media(max-width:1050px) {
  section { padding:18px 16px }
}
@media(max-width:420px) {
  .row { flex-wrap:wrap; gap:10px }
}
</style>
