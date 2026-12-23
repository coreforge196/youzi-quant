<script setup lang="ts">
/** 计划配置和分任务日志。模拟账户由服务端分配版本，提交时防止覆盖其他页面的变更。 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { CalendarClock, Settings2 } from 'lucide-vue-next'
import { api, jobNames, stageTimes, type StageKind, type Schedule, type Status } from '@/market'
import { flowRules, flowWindow, intradayTriggers, type Account, type Wallet } from '@/paper'
import DataList from '@/DataList.vue'
import TaskSchedule from '@/TaskSchedule.vue'
import { logLink } from '@/logLink'
import ConfirmDialog from '@/ConfirmDialog.vue'
const confirmation=ref<InstanceType<typeof ConfirmDialog>>()

type Summary = Wallet & Pick<Account,'auto_intraday'|'auto_buy'|'auto_message'|'version'>
interface Task {
  key:string
  stage?:StageKind
  kind:StageKind|'daily'|'increment'|'auto_intraday'|'discovery'|'news'|'train'|'model_paper'
  name:string
  timing:string
  state:string
  wallet?:Summary
  enabled?:boolean
}
const props = defineProps<{status:Status, running:boolean, research?:boolean}>()
const emit = defineEmits<{
  saved:[schedule:Schedule]
  refresh:[]
  notify:[message:string,failed:boolean]
}>()
const wallets = ref<Summary[]>([])
const lastDay = ref('')
const error = ref('')
const saving = ref(false)
const editing = ref(false)
const schedule = computed(() => props.status.schedule)
const hasAuto = computed(() => wallets.value.some(w => w.auto_buy || w.auto_intraday))
const tasks = computed(() => {
  const config = schedule.value
  if (!config) return []
  function stage(key:StageKind, description:string):Task {
    const enabled=props.status.stages?.[key] ?? true
    return {key,kind:key,stage:key,name:jobNames[key],timing:stageTimes[key]+' · '+description,
      state:!enabled?'已关闭':config!.enabled?'已开启':'总开关已关闭',enabled}
  }
  const rows:Task[] = [
    stage('auction','竞价后快照，仅观察'),
    {key:'discovery',kind:'discovery',name:'盘中发现',timing:'交易时段约每 2 分钟扫描',state:props.status.discovery_enabled?'已开启':'已关闭'},
    {key:'train',kind:'train',name:jobNames.train,timing:'盘外 · 新核验日训练'+(props.status.training?.processed?' · 已处理至 '+props.status.training.processed:''),
      state:props.status.training?.enabled?'已开启':'已关闭'},
    {key:'model_paper',kind:'model_paper',name:jobNames.model_paper,timing:'收盘训练后，只更新研究对照账户',
      state:!props.status.model_paper?.enabled?'已关闭':props.status.training?.enabled?'已开启':'仅手动训练后'},
    {key:'news',kind:'news',name:jobNames.news,timing:'每 5 分钟 · 公开新闻与公告',state:props.status.news_enabled?'已开启':'已关闭'},
    stage('tail','启动前观察'),
    stage('preview','生成待核验名单'),
    stage('recheck','对照初选与最新快照'),
    {key:'daily', kind:'daily', name:jobNames.daily, timing:config.run_time+' · 双源核验与归档', state:config.enabled?'已开启':'已关闭'},
    {key:'increment', kind:'increment', name:'沪深日线更新', timing:'选股归档后',
      state:!config.enabled ? '已暂停' : config.sync_market ? '已开启' : hasAuto.value ? '模拟盘联动' : '已关闭'}
  ]
  for (const wallet of wallets.value) {
    rows.push({
      key:'intraday-'+wallet.id, kind:'auto_intraday', name:'盘中模拟买入 · 账户 '+wallet.id,
      timing:wallet.auto_intraday && wallet.intraday_trigger ? intradayTriggers[wallet.intraday_trigger] : intradayTriggers.flow,
      state:!wallet.auto_intraday ? '已关闭' : props.status.discovery_enabled ? '已开启' : '已暂停，需开启盘中发现',
      wallet, enabled:!!wallet.auto_intraday
    })
  }
  if (!wallets.value.length) rows.push({key:'paper', kind:'auto_intraday', name:'盘中模拟买入', timing:'盘中发现后', state:'未开户'})
  return rows.filter(row => {
    const research = !!row.stage || row.kind === 'train' || row.kind === 'model_paper'
    return research === !!props.research
  })
})
const fields = {任务名称:(t:Task)=>t.name, 执行条件:(t:Task)=>t.timing, 状态:(t:Task)=>t.state}
let generation = 0
async function load() {
  const id = ++generation
  try {
    const data = await api<{accounts:Summary[],days:string[]}>('paper')
    if (id !== generation) return
    wallets.value = data.accounts
    lastDay.value = data.days.at(-1) ?? ''
    error.value = ''
  } catch (e) { if (id === generation) error.value = String(e) }
}
watch([() => props.status.jobs[0]?.id, () => props.running], () => {
  void load()
}, {immediate:true})

function syncAccounts(event:StorageEvent) {
  if (event.key==='paper-changed') void load()
}
onMounted(()=>{
  window.addEventListener('storage',syncAccounts)
  window.addEventListener('focus',load)
})
onUnmounted(()=>{
  window.removeEventListener('storage',syncAccounts)
  window.removeEventListener('focus',load)
})

async function toggleStage(task:Task) {
  if (!task.stage || saving.value) return
  saving.value=true
  try {
    await api('stages/'+task.stage,{put:{enabled:!task.enabled}})
    emit('notify', task.name+(task.enabled?'已关闭':'已开启'),false)
    emit('refresh')
  } catch (e) { emit('notify',String(e),true) }
  finally { saving.value=false }
}

async function toggleModelPaper() {
  const enabled=!props.status.model_paper?.enabled
  if (enabled && !await confirmation.value?.ask({
    title:'开启模型对照？', action:'确认开启',
    description:'每个策略使用独立的 4 万元模拟资金。只接收开启后当晚生成的信号，后续按核验行情模拟买入和退出。个人模拟账户不受影响。'
  })) return
  saving.value=true
  try {
    await api('model-paper/schedule',{put:{enabled}})
    emit('notify',enabled?'已开启模型对照，等待当晚训练':'已关闭新信号，已有委托与持仓继续结算',false)
    emit('refresh')
  } catch(e) { emit('notify',String(e),true) }
  finally { saving.value=false }
}

async function toggleTraining() {
  saving.value = true
  try {
    const next = await api<{enabled:boolean}>('study/model/schedule',{put:{enabled:!props.status.training?.enabled}})
    emit('notify',next.enabled?'已开启自动训练':'已关闭自动训练',false)
    emit('refresh')
  } catch(e) { emit('notify',String(e),true) }
  finally { saving.value=false }
}

async function toggleNews() {
  saving.value = true
  try {
    const result = await api<{enabled:boolean}>('events/schedule',{put:{enabled:!props.status.news_enabled}})
    emit('notify',result.enabled ? '已开启题材采集，服务运行时每 5 分钟更新' : '已关闭题材采集',false)
    emit('refresh')
  } catch (e) { emit('notify',String(e),true) }
  finally { saving.value=false }
}

async function toggleDiscovery() {
  saving.value = true
  try {
    const result = await api<{enabled:boolean}>('discovery/schedule',{put:{enabled:!props.status.discovery_enabled}})
    emit('notify',result.enabled ? '已开启盘中发现，服务运行时自动扫描' : '已关闭自动扫描',false)
    emit('refresh')
  } catch (e) { emit('notify',String(e),true) }
  finally { saving.value=false }
}

async function toggle(wallet:Summary, closeLegacy=false, switchToOfficial=false) {
  if (saving.value || props.running) return
  const enabled = !closeLegacy && (!wallet.auto_intraday || switchToOfficial)
  if (enabled && wallet.auto_buy) {
    emit('notify','请先关闭旧计划并处理已有收盘委托',true)
    return
  }
  if (enabled && !props.status.discovery_enabled) {
    emit('notify','请先开启盘中发现，再开启盘中模拟买入',true)
    return
  }
  const label = '账户 '+wallet.id+' · '+(enabled ? intradayTriggers.flow : intradayTriggers[wallet.intraday_trigger??'flow'])
  if (enabled) {
    const approved=await confirmation.value?.ask({
      title:label, action:wallet.auto_intraday?'切换至正式首名':'确认开启',
      description:'将使用单股全仓。' + flowRules
    })
    if (!approved || saving.value || props.running) return
  }
  saving.value = true
  try {
    const revision = {version:wallet.version,enabled}
    await api('paper/'+wallet.id+(closeLegacy?'/auto-buy':'/auto-intraday'), {
      put:enabled ? {...revision,trigger:'flow',single_full:true} : revision
    })
    emit('notify',closeLegacy?'已关闭旧计划，原委托保留':label+(enabled?' 已开启':' 已关闭'), false)
    emit('refresh')
  } catch (e) { emit('notify',String(e),true) }
  finally { await load(); saving.value=false }
}

</script>

<template>
  <ConfirmDialog ref="confirmation"/>
  <div class="plans">
    <section v-if="schedule">
      <div class="bar actions">
        <h2><CalendarClock :size="18"/>{{ research ? '分时筛选与研究' : '行情与模拟交易' }}</h2>
        <span>北京时间　上次检查 {{ status.last_check || '暂无' }}</span>
        <button v-if="!research" aria-haspopup="dialog" @click="editing=true"><Settings2 :size="15"/>设置时间与重试</button>
      </div>
      <TaskSchedule v-if="editing" :schedule="schedule" :last-check="status.last_check" :running="running"
        @close="editing=false" @saved="editing=false; emit('saved',$event)"
        @notify="(message,failed)=>emit('notify',message,failed)"/>
      <p v-if="error" role="alert">{{ error }} <button @click="load">重新读取</button></p>
      <DataList label="计划任务" :initial-size="20" :items="tasks" :identify="t=>t.key" :fields="fields">
        <template #任务名称="{row}"><strong>{{ row.name }}</strong></template>
        <template #执行条件="{row}">
          <div v-if="row.wallet" class="auto-options">
            <template v-if="row.wallet.auto_intraday && row.wallet.intraday_trigger!=='flow'">
              <span>旧计划 · {{ row.timing }}</span>
              <button :disabled="saving || running || row.wallet.day!==lastDay" @click="toggle(row.wallet,false,true)">切换至正式首名</button>
            </template>
            <template v-else>
              <a class="result-link" href="#screener">逆势补位 · 第 1 名</a>
              <span class="flow-size">单股全仓 · 智能止盈　{{ flowWindow }}</span>
            </template>
          </div>
          <template v-else>{{ row.timing }}</template>
        </template>
        <template #状态="{row}"><span :class="{chosen:row.state==='已开启'}">{{ row.state }}</span></template>
        <template #actions="{row}">
          <div class="controls">
            <template v-if="row.stage">
              <a class="result-link" :href="'#screener?strategy=stages&stage='+row.stage">看名单</a>
              <button :disabled="saving || (!schedule.enabled && !row.enabled)" :aria-label="row.name+(row.enabled?'关闭':'开启')" @click="toggleStage(row)">
                {{ row.enabled?'关闭':'开启' }}
              </button>
            </template>
            <template v-else-if="row.kind==='train'">
              <a class="result-link" href="#study?model">看验证</a>
              <button :disabled="saving" @click="toggleTraining" :aria-label="row.name+(status.training?.enabled?'关闭':'开启')">
                {{ status.training?.enabled?'关闭':'开启' }}
              </button>
            </template>
            <template v-else-if="row.kind==='model_paper'">
              <a class="result-link" href="#models">看对照</a>
              <button :disabled="saving || running" @click="toggleModelPaper" :aria-label="row.name+(status.model_paper?.enabled?'关闭':'开启')">
                {{ status.model_paper?.enabled?'关闭':'开启' }}
              </button>
            </template>
            <template v-else-if="row.kind==='news'">
              <a class="result-link" href="#events">看题材</a>
              <button :disabled="saving" @click="toggleNews" :aria-label="row.name+(status.news_enabled?'关闭':'开启')">
                {{ status.news_enabled?'关闭':'开启' }}
              </button>
            </template>
            <button v-else-if="row.kind==='discovery'" :disabled="saving || running" @click="toggleDiscovery">
              {{ status.discovery_enabled?'关闭':'开启' }}
            </button>
            <button v-else-if="row.wallet?.auto_buy" :disabled="saving || running"
              @click="toggle(row.wallet,true)">关闭旧计划</button>
            <button v-else-if="row.wallet" :disabled="running || saving || (!row.enabled && row.wallet.day!==lastDay)"
              :aria-label="row.name+(row.enabled?'关闭':'开启')" @click="toggle(row.wallet)">
              {{ row.enabled ? '关闭' : row.wallet.day===lastDay ? '开启' : '请到模拟盘同步' }}
            </button>
            <a v-else-if="row.kind==='auto_intraday'" href="#paper">开户</a>
            <button v-else aria-haspopup="dialog" :aria-label="row.name+'设置'" @click="editing=true">设置</button>
            <a class="log-link" :aria-label="row.name+'执行日志'" :href="logLink(row.kind,row.wallet?.id)">执行日志</a>
          </div>
        </template>
      </DataList>
      <p v-if="research">分时筛选跟随自动选股总开关。训练和模型对照独立记账，不改变个人模拟账户。</p>
      <p v-else>盘中扫描只核验上一交易日的正式第 1 名，未成交不递补。新自动持仓按核验日线执行智能止盈，旧仓手动卖出。</p>
    </section>
  </div>
</template>

<style scoped>
.plans { display:grid; grid-template-columns:minmax(0,1fr); gap:16px }
.bar { display:flex; align-items:center; gap:14px; padding:16px 20px; flex-wrap:wrap }
.bar span,p { color:var(--muted); font-size:13px }
.bar button { margin-left:auto }
h2 { gap:9px }
h2 svg,.chosen { color:var(--accent) }
.auto-options { display:flex; align-items:center; flex-wrap:wrap; gap:8px }
.auto-options button { padding:6px 10px }
.flow-size { color:var(--nav); font-size:13px; white-space:nowrap }
.controls { display:flex; gap:10px; justify-content:flex-end; align-items:center }
.controls button { padding:6px 12px }
.result-link,.log-link { display:inline-flex; align-items:center; padding:6px 12px; border:1px solid var(--border); border-radius:7px }
.result-link:hover,.log-link:hover { background:var(--soft); color:var(--accent) }
p { padding:12px 20px; border-top:1px solid var(--border); line-height:1.6 }
.plans :deep(table[aria-label="计划任务"] :is(th,td):not(:last-child)) { text-align:left }
@media(max-width:760px) {
  .bar { padding:14px; gap:8px }
  .bar span { order:3; width:100% }
  .plans :deep(table[aria-label="计划任务"] thead) { display:none }
  .plans :deep(table[aria-label="计划任务"] tr) { display:grid; grid-template-columns:1fr auto; padding:12px; border-top:1px solid var(--border) }
  .plans :deep(table[aria-label="计划任务"] td) { border:0; padding:5px }
  .plans :deep(table[aria-label="计划任务"] td:nth-child(2)) { grid-row:2; color:var(--muted) }
  .plans :deep(table[aria-label="计划任务"] td:last-child) { grid-column:1/-1 }
}
</style>
