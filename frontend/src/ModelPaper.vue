<script setup lang="ts">
/** 对照账户只用于研究，各策略独立记账，不与个人模拟盘互相下单。 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowLeft, RefreshCw } from 'lucide-vue-next'
import DataList from '@/DataList.vue'
import SelectField from '@/SelectField.vue'
import { logLink } from '@/logLink'
import { api, percent, tone, type Status } from '@/market'

interface Position {
  code:string
  entry:string
  shares:number
  cost:number
  value:number
  profit:number
  trigger:string|null
  reason:string|null
}
interface Order {
  signal:string
  code:string
  shares:number
  limit:number
}
interface Trade {
  code:string
  signal:string
  entry:string
  exit:string
  shares:number
  profit:number
  net:number
  reason:string
  at_open:boolean
}
interface ModelAccount {
  key:string
  name:string
  hold:number
  dynamic:boolean
  capital:number
  balance:number
  profit:number
  total:number
  realized:number
  floating:number
  fees:number
  drawdown:number
  win:number|null
  closed:number
  positions:Position[]
  pending:Order[]
  trades:Trade[]
}
interface Overview {
  enabled:boolean
  started:string|null
  day:string|null
  message:string
  accounts:ModelAccount[]
}

const props = defineProps<{status:Status, preferred?:string}>()
const overview = ref<Overview>()
const loading = ref(false)
const error = ref('')
const showAll = ref(false)
const rulesOpen = ref(false)
const accounts = computed(() => overview.value?.accounts ?? [])
const account = computed(() => accounts.value.find(row => row.key === props.preferred))
const active = computed(() => accounts.value.filter(row =>
  row.positions.length || row.pending.length || row.closed > 0 || row.trades.length
))
const visible = computed(() => showAll.value ? accounts.value : active.value)
const message = computed(() => overview.value?.message
  .replaceAll('模型模拟盘', '模型对照')
  .replaceAll('模型账户', '对照账户'))
const tabs = ['持仓','待买入','已平仓'] as const
const tab = ref<typeof tabs[number]>('持仓')
const job = computed(() => props.status.jobs.find(item => item.kind==='train'))
const money = new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}).format
const rate = (value:number|null) => value===null ? '—' : value.toFixed(2)+'%'

function accountLink(key: string) {
  return '#models?model=' + encodeURIComponent(key)
}

function switchAccount(event: Event) {
  const field = event.target as HTMLSelectElement
  location.hash = accountLink(field.value)
}

// 从历史报告直达指定策略时，优先展示有记录的页签。定时刷新保持当前页签。
watch(() => account.value?.key, () => {
  const row = account.value
  if (row) tab.value = row.positions.length ? '持仓' : row.pending.length ? '待买入' : row.closed ? '已平仓' : '持仓'
})

let version = 0
async function refresh() {
  const current = ++version
  loading.value = true
  error.value = ''
  try {
    const next = await api<Overview>('model-paper')
    if (current===version) overview.value = next
  } catch (cause) {
    if (current===version) error.value = String(cause)
  } finally {
    if (current===version) loading.value = false
  }
}
watch([() => job.value?.id, () => job.value?.state], () => {
  if (!overview.value || job.value?.state!=='running') refresh()
}, {immediate:true})
onBeforeUnmount(() => { version++ })
</script>

<template>
  <section class="model-paper" aria-label="模型对照">
    <div class="section-title">
      <div>
        <h2>对照账户</h2>
        <p class="scope">各策略单独记账，仅供研究，不影响个人模拟盘。</p>
      </div>
      <div class="actions">
        <a href="#researchTasks">管理计划</a>
        <a :href="logLink('model_paper')">执行日志</a>
        <a :href="logLink('train')">训练日志</a>
        <button :disabled="loading" @click="refresh"><RefreshCw :size="15"/>刷新</button>
      </div>
    </div>
    <p v-if="error" class="notice warn" role="alert">{{ error }}{{ overview ? '，保留上次读取的结果。' : '' }}</p>
    <p v-if="!overview && loading" class="empty">正在读取对照账户…</p>
    <template v-if="overview">
      <div class="state" role="status">
        <strong>{{ overview.enabled ? '研究记录已开启' : '研究记录已关闭' }}</strong>
        <span>{{ message }}</span>
        <button :aria-expanded="rulesOpen" @click="rulesOpen=!rulesOpen">
          {{ rulesOpen ? '收起规则' : '记账规则' }}
        </button>
      </div>
      <p v-if="rulesOpen" class="rules">
        <span v-if="overview.started">开始于 {{ overview.started }}。</span>
        <span v-if="overview.day">日线核验至 {{ overview.day }}。</span>
        仅接收启用后当晚生成的信号。核验次日行情后按开盘价模拟撮合，买价须低于限价，不补买历史信号。
      </p>
      <div v-if="!account" class="actions row-filter">
        <span v-if="!accounts.length">暂无对照账户</span>
        <span v-else-if="!active.length">目前没有委托、持仓或平仓记录。</span>
        <span v-else>有记录的账户 {{ active.length }} 个，共 {{ accounts.length }} 个</span>
        <button v-if="active.length < accounts.length" :aria-pressed="showAll" @click="showAll=!showAll">
          {{ showAll ? '只看有记录的账户' : '查看全部 ' + accounts.length + ' 个账户' }}
        </button>
      </div>
      <DataList v-if="!account && visible.length" label="对照账户列表" mobile-sort :items="visible" :identify="a=>a.key"
        :reset="(overview.day ?? '') + showAll"
        :fields="{策略:a=>a.name,净资产:a=>a.balance,净盈亏:a=>a.profit,净收益率:a=>a.total,胜率:a=>a.win,平仓笔数:a=>a.closed,最大回撤:a=>a.drawdown,持仓:a=>a.positions.length,待买入:a=>a.pending.length}">
        <template #策略="{row}"><b>{{ row.name }}</b></template>
        <template #净资产="{row}">{{ money(row.balance) }}</template>
        <template #净盈亏="{row}"><b :class="tone(row.profit)">{{ money(row.profit) }}</b></template>
        <template #净收益率="{row}"><b :class="tone(row.total)">{{ percent(row.total) }}</b></template>
        <template #胜率="{row}">{{ rate(row.win) }}</template>
        <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
        <template #actions="{row}"><a :href="accountLink(row.key)">查看明细</a></template>
      </DataList>
      <template v-if="account">
        <div class="actions toolbar">
          <a href="#models"><ArrowLeft :size="15"/>返回列表</a>
          <SelectField>
            <select aria-label="选择对照账户" :value="account.key" @change="switchAccount">
              <option v-for="row in overview.accounts" :key="row.key" :value="row.key">{{ row.name }}</option>
            </select>
          </SelectField>
          <span>买入后第 {{ account.hold }} 个交易日计划退出{{ account.dynamic ? '，可提前止损或跟踪止盈' : '' }}</span>
        </div>
        <div class="stats">
          <div>净资产（元）<b>{{ money(account.balance) }}</b>本金 {{ money(account.capital) }}</div>
          <div>净盈亏（元）<b :class="tone(account.profit)">{{ money(account.profit) }}</b>净收益率 {{ percent(account.total) }}</div>
          <div>已实现盈亏<b>{{ money(account.realized) }}</b>浮动 {{ money(account.floating) }}</div>
          <div>胜率<b>{{ rate(account.win) }}</b>平仓 {{ account.closed }} 笔</div>
          <div>最大回撤<b>{{ percent(account.drawdown) }}</b>费用 {{ money(account.fees) }} 元</div>
        </div>
        <div class="list-filters">
          <button v-for="name in tabs" :key="name" :aria-pressed="tab===name" @click="tab=name">{{ name }}</button>
        </div>
        <DataList v-if="tab==='持仓'" label="对照账户持仓" :items="account.positions" :identify="p=>p.code" :reset="account.key"
          :fields="{股票:p=>p.code,买入日:p=>p.entry,股数:p=>p.shares,持仓成本:p=>p.cost,市值:p=>p.value,浮动盈亏:p=>p.profit,退出触发日:p=>p.trigger,原因:p=>p.reason}">
          <template #持仓成本="{row}">{{ money(row.cost) }}</template>
          <template #市值="{row}">{{ money(row.value) }}</template>
          <template #浮动盈亏="{row}"><b :class="tone(row.profit)">{{ money(row.profit) }}</b></template>
        </DataList>
        <DataList v-else-if="tab==='待买入'" label="对照账户待买入委托" :items="account.pending" :identify="o=>o.signal+o.code" :reset="account.key"
          :fields="{信号日:o=>o.signal,股票:o=>o.code,股数:o=>o.shares,限价:o=>o.limit}">
          <template #限价="{row}">{{ money(row.limit) }}</template>
        </DataList>
        <DataList v-else label="对照账户平仓记录" :items="account.trades" :identify="t=>t.code+t.entry" :reset="account.key"
          :fields="{股票:t=>t.code,信号日:t=>t.signal,买入日:t=>t.entry,平仓日:t=>t.exit,成交时点:t=>t.at_open?'开盘':'收盘',股数:t=>t.shares,退出原因:t=>t.reason,净盈亏:t=>t.profit,单笔净收益率:t=>t.net}">
          <template #净盈亏="{row}"><b :class="tone(row.profit)">{{ money(row.profit) }}</b></template>
          <template #单笔净收益率="{row}">{{ percent(row.net) }}</template>
        </DataList>
      </template>
    </template>
  </section>
</template>

<style scoped>
.model-paper { font-variant-numeric:tabular-nums }
.section-title,.actions,.state { flex-wrap:wrap; gap:12px }
.state,.rules,.stats,.toolbar span,.section-title a { font-size:13px }
.actions button { padding:7px 12px }
.state { display:flex; padding:10px 18px; line-height:1.6; color:var(--nav); background:var(--tint) }
.scope,.row-filter { color:var(--muted); font-size:13px }
.scope { margin-top:3px }
.row-filter { padding:16px 18px }
.state strong { color:var(--nav) }
.state button { margin-left:auto; color:var(--accent) }
.toolbar a { display:inline-flex; align-items:center; gap:5px; font-size:13px }
.rules,.toolbar,.notice { margin:12px 18px; line-height:1.7 }
.rules,.stats,.toolbar span { color:var(--muted) }
.toolbar { margin-block:18px }
.stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(148px,1fr)); gap:16px; padding:18px; background:var(--tint) }
.stats div { display:grid; gap:5px }
.stats b { font-size:20px }
.stats b:not(.up,.down) { color:var(--ink) }
.list-filters button { border-radius:6px; padding:6px 10px }
.list-filters button[aria-pressed=true] { background:var(--soft); color:var(--accent); font-weight:600 }
@media(max-width:600px) {
  .rules,.toolbar,.notice { margin-inline:12px }
  .state,.stats,.row-filter { padding:12px; gap:8px }
  .stats { grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px 6px }
  .stats b { font-size:17px }
}
</style>
