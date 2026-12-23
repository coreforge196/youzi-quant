<script setup lang="ts">
import SelectField from '@/SelectField.vue'
/** 单机模拟交易工作台。下单、撤单与推进都要求账户版本一致。 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowRight, CalendarClock, ChartNoAxesCombined, ListChecks, RefreshCw, Settings2, Trash2, WalletCards } from 'lucide-vue-next'
import { api, percent, tone, type Status } from '@/market'
import { flowWindow, intradayTriggers, money, type Account, type Wallet, type Quote, type Ticket } from '@/paper'
import { pattern } from '@/patterns'
import OutlookPanel from '@/OutlookPanel.vue'
import { logLink } from '@/logLink'
import DataList from '@/DataList.vue'
import OfficialRanking from '@/OfficialRanking.vue'
import type { OfficialList } from '@/flow'
import MarketChart from '@/MarketChart.vue'
import ConfirmDialog from '@/ConfirmDialog.vue'
import PanelDialog from '@/PanelDialog.vue'
import PaperAccountForm from '@/PaperAccountForm.vue'
const confirmation=ref<InstanceType<typeof ConfirmDialog>>()

const props = defineProps<{
  status: Status
  running: boolean
  seed?: {code:string, day:string, account?:number}
}>()
const emit = defineEmits<{ notify:[message:string, failed:boolean], update:[] }>()
const days = ref<string[]>([])
const wallets = ref<Wallet[]>([])
const account = ref<Account>()
const ranking = ref<OfficialList>()
const creating = ref(false)
const sellPrice = ref<HTMLInputElement>()
const locked = computed(() => !!(account.value?.auto_intraday && account.value.single_full))
const flowPlan = computed(() => account.value?.auto_intraday && account.value.intraday_trigger === 'flow')
const start = computed(() => days.value.at(-1) ?? '')
const capital = ref<number | ''>(props.status.plan?.capital ?? 40000)
const busy = ref(false)
const error = ref('')
const code = ref('')
const matching = ref(false)
const quoting = ref(false)
const reloadQuote = ref(0)
const review = ref('')
const side = ref<'buy'|'sell'>('buy')
const price = ref<number>()
const lots = ref(1)
const quote = ref<Quote>()
const problem = ref('')
const tabs = { 持仓: 'holdings', 委托: 'orders', 成交: 'trades', 资金记录: 'ledger' } as const
type AccountTab = keyof typeof tabs
const tab = ref<AccountTab>('持仓')
const pending = computed(() => account.value?.orders.filter(o => o.state === 'pending').length ?? 0)
const relevantJob = computed(() => props.status.jobs.find(j => ['increment', 'select', 'daily', 'auto_buy', 'auto_intraday'].includes(j.kind)))
const syncJob = computed(() => props.status.jobs.find(j => j.kind === 'increment'))
const canUpdate = computed(() => {
  if (!account.value) return false
  if (account.value.unverified_day) return true
  if (!props.status.market_cutoff) return false
  // 接口给出的是自然日截止时间。周末不提示已结算至周五的账户再更新日线。
  const cutoff = new Date(props.status.market_cutoff + 'T00:00:00Z')
  if (!Number.isFinite(cutoff.getTime())) return false
  if (cutoff.getUTCDay() === 6) cutoff.setUTCDate(cutoff.getUTCDate() - 1)
  if (cutoff.getUTCDay() === 0) cutoff.setUTCDate(cutoff.getUTCDate() - 2)
  return cutoff.toISOString().slice(0, 10) > account.value.day
})
function orderState(ticket:Ticket) {
  if (ticket.state !== 'pending') return {filled:'已成交',expired:'未成交',cancelled:'已撤单'}[ticket.state]
  if (account.value?.following) return '待撮合'
  return account.value?.unverified_day ? '待核验' : '待日线'
}
const holding = computed(() => account.value?.holdings.find(p => p.code === code.value))
const reviewed = computed(() => account.value?.holdings.find(p=>p.code===review.value))
const tickets = computed(() => [...(account.value?.orders ?? [])].reverse().filter(o => tab.value !== '成交' || o.state === 'filled'))
const limit = computed(() => Math.round((price.value || 0)*100))
const shares = computed(() => lots.value*100)
const amount = computed(() => shares.value*limit.value)
const estimate = computed(() => Math.round(amount.value*(side.value === 'buy' ? 8 : 13)/10000))
const showOrder = computed(() => !locked.value || (side.value === 'sell' && !!holding.value))
const blocked = computed(() => {
  if (side.value === 'buy' && locked.value) {
    return flowPlan.value
      ? '仅买逆势补位，手动买入请先关闭盘中自动买入'
      : '仅买盘中首选，手动买入请先关闭盘中自动买入'
  }
  if (!quote.value || !account.value || quote.value.code !== code.value) return '请先输入股票代码'
  if (limit.value < 1 || !Number.isInteger(lots.value) || lots.value < 1 || lots.value > 10000) return '请填写限价和手数'
  if (side.value === 'sell') {
    if (!holding.value) return '当前账户没有这只股票'
    if (shares.value > holding.value.available) return holding.value.locked_today ? '今日买入的股份下个交易日可卖' : '可卖数量不足'
    return ''
  }
  if (quote.value.reason) return quote.value.reason
  if (limit.value < account.value.minimum || limit.value > account.value.maximum) return '限价超出买入范围'
  return amount.value + estimate.value > account.value.available ? '可用资金不足' : ''
})
const ticketFields = {
  委托日:(t:Ticket)=>t.day, 股票:(t:Ticket)=>t.name, 方向:(t:Ticket)=>t.side, 股数:(t:Ticket)=>t.shares,
  来源:(t:Ticket)=>t.source === 'smart_exit' ? '智能止盈' : t.source === 'auto_intraday' ? '盘中自动' : t.source === 'intraday' ? '盘中' : t.source === 'auto' ? '自动 · 第'+t.rank+'名' : '手动',
  限价:(t:Ticket)=>t.limit, 状态:orderState, 处理日:(t:Ticket)=>t.settled,
  成交价:(t:Ticket)=>t.price, 费用:(t:Ticket)=>t.fee, 已实现盈亏:(t:Ticket)=>t.pnl, 说明:(t:Ticket)=>t.reason
}
function select(symbol:string, action:'buy'|'sell'='buy') {
  side.value = action
  code.value = symbol
  lots.value = 1
  if (quote.value?.code === symbol) price.value = quote.value.close/100
}
async function sell(symbol: string) {
  select(symbol, 'sell')
  await nextTick()
  sellPrice.value?.focus()
}
function activate(value:Account) {
  if (account.value?.id !== value.id) {
    review.value = ''
  }
  account.value = value
  localStorage.setItem('paper-wallet', String(value.id))
  wallets.value = [value, ...wallets.value.filter(w => w.id !== value.id)]
  creating.value = false
}
function notifyAccounts() {
  localStorage.setItem('paper-changed', String(Date.now()))
}
async function readAccount(id:number) {
  const current = await api<Account>('paper/'+id)
  if (!current.following || current.orders.some(o => o.state === 'pending')) return current
  // 只结算现有持仓，旧委托保持原状，等待用户处理。
  try {
    return await api<Account>('paper/'+id+'/sync', {post:{version:current.version}})
  } catch (e) {
    error.value = String(e)
    return current
  }
}
function route() {
  const query = new URLSearchParams(location.hash.startsWith('#paper?') ? location.hash.split('?')[1] : '')
  const id = Number(query.get('account'))
  const selected = (Object.keys(tabs) as AccountTab[]).find(item => tabs[item] === query.get('tab'))
  return { account: Number.isSafeInteger(id) && id > 0 ? id : undefined, tab: selected }
}
function tabLink(id:number, item:AccountTab) {
  return '#paper?account=' + id + '&tab=' + tabs[item]
}
function replaceTab(item:AccountTab) {
  tab.value = item
  if (account.value && location.hash.split('?')[0] === '#paper') {
    history.replaceState(history.state, '', tabLink(account.value.id, item))
  }
}
async function load(id?:number, ignoreSeed=false) {
  busy.value = true
  error.value = ''
  try {
    const overview = await api<{days:string[],accounts:Wallet[]}>('paper')
    days.value = overview.days
    wallets.value = overview.accounts
    const seed = ignoreSeed ? undefined : props.seed
    const saved = Number(localStorage.getItem('paper-wallet'))
    const preferred = id ?? seed?.account ?? route().account
    const selected = wallets.value.find(w=>w.id===preferred)?.id
      ?? wallets.value.find(w=>w.id===saved)?.id ?? wallets.value[0]?.id
    const switchAccount = account.value?.id !== selected
    if (selected) {
      activate(await readAccount(selected))
      if (switchAccount) {
        const linked = route()
        const requested = linked.account && linked.account !== selected ? undefined : linked.tab
        tab.value = requested ?? (pending.value ? '委托' : '持仓')
        if ((id || linked.account) && linked.account !== selected) replaceTab(tab.value)
      }
    }
    else {
      account.value = undefined
      creating.value = true
    }
    if (seed) select(seed.code, seed.account === selected && !!selected ? 'sell' : 'buy')
    else if (!switchAccount && id && code.value) {
      if (side.value === 'sell' && !holding.value) select('')
      else reloadQuote.value++
    }
    else select('')
  } catch (e) { error.value = String(e) }
  finally { busy.value = false }
}
// 后台完成后重读账户，自动撮合只由后端执行。
watch([() => relevantJob.value?.id, () => relevantJob.value?.state], async () => {
  const current = account.value
  if (!relevantJob.value || relevantJob.value.state === 'running' || busy.value || creating.value || !current) return
  if (!current.auto_buy && !current.auto_intraday && relevantJob.value.kind !== 'increment') return
  try {
    const [fresh, overview] = await Promise.all([
      api<Account>('paper/'+current.id), api<{days:string[]}>('paper')
    ])
    if (account.value !== current || busy.value || creating.value) return
    days.value = overview.days
    if (fresh.version !== current.version && !(fresh.auto_buy && current.auto_buy) && !(fresh.auto_intraday && current.auto_intraday)) {
      error.value = '账户已变化，请刷新后重试'
      return
    }
    if (fresh.following && !fresh.orders.some(o => o.state === 'pending')) {
      const synced = await readAccount(current.id)
      if (account.value === current && !busy.value && !creating.value) activate(synced)
    } else if (fresh.version !== current.version || fresh.following !== current.following || fresh.unverified_day !== current.unverified_day) {
      activate(fresh)
    }
  } catch (e) { error.value = String(e) }
})
watch([code, side, reloadQuote, () => account.value?.version, () => account.value?.id], async (_, __, cleanup) => {
  quote.value = undefined
  price.value = undefined
  problem.value = ''
  quoting.value = false
  if (!showOrder.value || !account.value || !/^\d{6}$/.test(code.value)) return
  quoting.value = true
  let stale = false
  cleanup(() => { stale = true })
  try {
    const q = await api<Quote>('paper/'+account.value.id+'/intraday/'+code.value+'?side='+side.value)
    if (stale) return
    if (q.day !== account.value.day) throw new Error('账户日期已变化，请刷新')
    quote.value = q
    price.value = q.close/100
  } catch (e) { if (!stale) problem.value = String(e) }
  finally { if (!stale) quoting.value = false }
})
async function send(path:string, payload:object = {}) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    matching.value = path.startsWith('intraday')
    const create = path === 'new'
    const endpoint = create ? 'paper' : 'paper/'+account.value!.id+'/'+path
    const value = await api<Account>(endpoint,{post:create ? payload : {version:account.value!.version,...payload}})
    if (value.following && !value.orders.some(o => o.state === 'pending')) {
      activate(await readAccount(value.id))
    } else activate(value)
    notifyAccounts()
    if (create) {
      select(props.seed?.code ?? '')
      replaceTab('持仓')
    } else if (matching.value) {
      if (locked.value) select('')
      replaceTab('持仓')
      review.value = ''
    } else replaceTab('委托')
    const fill = value.orders.at(-1)
    const text = create ? '模拟账户已创建，自动买入默认关闭' : matching.value && fill
      ? '盘中模拟'+(fill.side==='sell'?'卖出':'买入')+' '+fill.name+' '+fill.shares+' 股 · '+money(fill.price)+' 元'
      : path==='advance' ? '已结算至 '+value.day : '委托已撤销'
    emit('notify',text,false)
  } catch (e) {
    error.value = String(e)
    if (matching.value) reloadQuote.value++
  } finally {
    matching.value = false
    busy.value = false
  }
}

function openManager() {
  error.value = ''
  capital.value = props.status.plan?.capital ?? 40000
  creating.value = true
}
function closeManager() {
  creating.value = false
  error.value = ''
}
function createAccount(value: number) {
  if (!creating.value || !start.value) return
  return send('new', { day: start.value, capital: value })
}

/** 旧委托涉及冻结资金和股份，先核对委托内容，再对确认时的账户版本操作。 */
async function processLegacy(ticket?: Ticket) {
  const current = account.value
  if (!current || busy.value || !pending.value) return
  if (ticket ? ticket.state !== 'pending' : !current.following) return
  const approved = await confirmation.value?.ask(ticket ? {
    title: '撤销模拟委托？',
    action: '确认撤单',
    description: '账户 ' + current.id + ' · ' + ticket.name + ' ' + ticket.code + '，' +
      (ticket.side === 'buy' ? '买入' : '卖出') + ' ' + ticket.shares + ' 股，限价 ' + money(ticket.limit) + ' 元。'
  } : {
    title: '处理旧委托？',
    action: '确认撮合',
    description: '账户 ' + current.id + ' 的 ' + pending.value + ' 笔旧委托将按 ' +
      current.following + ' 的开盘行情尝试撮合，并结算持仓。'
  })
  if (!approved || busy.value) return
  if (account.value !== current) {
    error.value = '账户已变化，请核对委托后重试'
    return
  }
  await send(ticket ? 'orders/' + ticket.id + '/cancel' : 'advance')
}

async function deleteAccount() {
  const current = account.value
  if (!current || busy.value) return
  // 先退出管理窗口，保证删除确认不会和表单重叠。
  closeManager()
  const approved=await confirmation.value?.ask({
    title:'删除模拟账户 '+current.id+'？', action:'确认删除', danger:true,
    description:'起始日 '+current.start+'。该账户的持仓、委托和资金记录将永久删除，不能恢复。'
  })
  if (busy.value || account.value !== current) return
  if (!approved) {
    creating.value = true
    return
  }
  busy.value = true
  error.value = ''
  try {
    await api('paper/'+current.id, { delete: { version:current.version } })
    notifyAccounts()
    localStorage.removeItem('paper-wallet')
    wallets.value = wallets.value.filter(w => w.id !== current.id)
    account.value = undefined
    creating.value = true
    select('')
    emit('notify','模拟账户已删除', false)
    await load(undefined, true)
  } catch (e) { error.value = String(e) }
  finally { busy.value = false }
}

async function place() {
  const wallet = account.value
  if (blocked.value || !wallet || busy.value) return
  const order = {code:code.value, shares:shares.value, limit:limit.value}
  const direction = side.value
  const label = direction === 'sell' ? '卖出' : '买入'
  const approved = await confirmation.value?.ask({
    title:'确认盘中模拟'+label+'？', action:'确认模拟'+label,
    description:'账户 '+wallet.id+' · '+quote.value?.name+' '+order.code+' · '+order.shares+' 股，限价 '+money(order.limit)+' 元。提交后重新取价，未满足条件不挂单。'
  })
  if (!approved) return
  if (wallet !== account.value || direction !== side.value || order.code !== code.value) {
    error.value = '账户或股票已变化，请核对后重新提交'
    return
  }
  await send(direction === 'sell' ? 'intraday/sell' : 'intraday', order)
}
function followLink() {
  if (location.hash.split('?')[0] !== '#paper') return
  if (creating.value && !busy.value && account.value) closeManager()
  review.value = ''
  const linked = route()
  if (linked.account && linked.account !== account.value?.id) {
    if (!busy.value) load(linked.account, true)
    return
  }
  tab.value = linked.tab ?? (pending.value ? '委托' : '持仓')
}
onMounted(() => {
  window.addEventListener('hashchange', followLink)
  load()
})
onBeforeUnmount(() => window.removeEventListener('hashchange', followLink))
watch(() => props.status.plan?.capital, value => { if (value && !account.value) capital.value = value })
</script>

<template>
  <ConfirmDialog ref="confirmation"/>
  <div class="desk">
    <div class="account-bar actions">
      <SelectField v-if="wallets.length > 1 || (wallets.length && !account)">
        <select aria-label="模拟账户" :disabled="busy" :value="account?.id ?? ''"
          @change="load(Number(($event.target as HTMLSelectElement).value), true)">
          <option v-if="!account" disabled value="">选择已有账户</option>
          <option v-for="w in wallets" :value="w.id" :key="w.id">模拟账户 {{ w.id }}</option>
        </select>
      </SelectField>
      <h2 v-else-if="account"><WalletCards :size="19"/>模拟账户 {{ account.id }}</h2>
      <span v-if="account" class="settled">持仓结算至 {{ account.day }}</span>
      <div class="account-tools">
        <button :disabled="busy" aria-label="刷新账户" title="刷新账户" @click="load(account?.id, true)"><RefreshCw :size="15"/></button>
        <button v-if="account" :disabled="busy" aria-haspopup="dialog" @click="openManager">
          <Settings2 :size="15"/>账户管理
        </button>
      </div>
      <button v-if="account?.following && pending" class="primary" :disabled="busy" @click="processLegacy()">
        处理旧委托至 {{ account.following }}<ArrowRight :size="16"/>
      </button>
    </div>
    <PanelDialog v-if="creating && account" title="账户管理" :busy="busy" @close="closeManager">
      <div class="manage">
        <div class="managed-wallet actions">
          <div>
            <strong>模拟账户 {{ account.id }}</strong>
            <p>本金 {{ money(account.capital) }} 元 · 起始 {{ account.start }}</p>
          </div>
          <button type="button" class="remove" :disabled="busy" @click="deleteAccount"><Trash2 :size="15"/>删除账户</button>
        </div>
        <h3>新建账户</h3>
        <PaperAccountForm v-model="capital" :day="start" :seed="seed?.code" :busy="busy" :error="error" @create="createAccount"/>
      </div>
    </PanelDialog>
    <p v-if="error && !creating" role="alert" class="notice warn">{{ error }}</p>
    <section v-if="creating && !account" class="panel">
      <h2>新建模拟账户</h2>
      <PaperAccountForm v-model="capital" :day="start" :seed="seed?.code" :busy="busy" :error="error" @create="createAccount"/>
    </section>
    <template v-else-if="account">
      <div v-if="pending || canUpdate" class="replay actions" role="status">
        <div>
          <strong v-if="pending">{{ pending }} 笔旧委托占用资金或股份，可在「委托」中撤单</strong>
          <p v-if="pending">旧委托不会在开盘时自动成交。{{ account.following ? '处理旧委托会按对应开盘价尝试撮合。' : '同一股票盘中交易前请先撤单。' }}</p>
          <p v-if="canUpdate && !account.following">可更新已收盘行情，用于结算持仓。</p>
        </div>
        <button v-if="!account.following" :disabled="busy || running || !canUpdate" @click="emit('update')">
          <RefreshCw :size="15"/>{{ syncJob?.state==='running' ? '更新中' : '更新日线' }}
        </button>
      </div>
      <section aria-label="账户概览">
        <div class="balances">
          <div><span>总资产（元）</span><b>{{ money(account.equity) }}</b><small>本金 {{ money(account.capital) }}</small></div>
          <div><span>累计盈亏</span><b :class="tone(account.equity-account.capital)">{{ money(account.equity-account.capital) }}</b>
            <small>{{ percent((account.equity/account.capital-1)*100) }}</small></div>
          <div><span>可用资金</span><b>{{ money(account.available) }}</b><small>冻结 {{ money(account.frozen) }}</small></div>
          <div><span>持仓市值</span><b>{{ money(account.market) }}</b><small>已实现 {{ money(account.realized) }}</small></div>
          <div><span>累计费用</span><b>{{ money(account.fees) }}</b><small>起始 {{ account.start }}</small></div>
        </div>
        <div class="automation">
          <div class="plan">
            <div>
              <strong v-if="account.auto_intraday">
                <a v-if="flowPlan" href="#screener">{{ intradayTriggers.flow }}</a>
                <template v-else>{{ intradayTriggers[account.intraday_trigger ?? 'prelaunch'] }}</template>
              </strong>
              <strong v-else>{{ account.auto_buy ? '收盘自动买入已开启' : '手动交易' }}</strong>
              <span v-if="account.auto_intraday" :class="{paused: !status.discovery_enabled}">
                {{ status.discovery_enabled ? '盘中自动买入已开启' : '盘中发现已关闭，自动买入暂停' }}
              </span>
              <span v-else-if="!account.auto_buy">盘中自动买入已关闭</span>
            </div>
            <p v-if="account.auto_intraday">
              <template v-if="flowPlan">下一交易日 {{ flowWindow }} 核验，单股全仓。新仓智能止盈，仍可手动卖出</template>
              <template v-else>{{ account.single_full ? '单股全仓，未成交不递补' : '每轮 1 手，最多 3 只' }}，手动卖出</template>
            </p>
            <p v-if="locked && seed && side==='buy' && code===seed.code" class="paused">
              未带入 {{ seed.code }}。手动买入需先关闭盘中自动买入。
            </p>
          </div>
          <div class="links">
            <a href="#tasks"><CalendarClock :size="15"/>管理计划</a>
            <a v-if="account.auto_intraday" :href="logLink('auto_intraday',account.id)"><ListChecks :size="15"/>执行日志</a>
            <a v-if="account.auto_buy" :href="logLink('auto_buy',account.id)"><ListChecks :size="15"/>收盘日志</a>
          </div>
        </div>
      </section>
      <OfficialRanking :status="status" :account="account" @ranking="ranking=$event"/>
      <section class="order" v-if="showOrder">
        <div class="order-top">
          <h2>{{ locked ? '盘中卖出' : '盘中模拟交易' }}</h2>
          <span v-if="locked && holding">{{ holding.name }} {{ holding.code }}　可卖 {{ holding.available }} 股</span>
          <span v-else>买入范围 {{ money(account.minimum) }}～{{ money(account.maximum) }} 元</span>
          <button v-if="locked" :disabled="busy" @click="select('')">取消卖出</button>
        </div>
        <p>交易日 09:30–11:30、13:00–14:57。按提交后的新增成交模拟撮合，未成交不挂单。今天买入的股份下一交易日可卖。</p>
        <form class="actions" @submit.prevent="place">
          <div v-if="!locked" class="periods">
            <button type="button" :disabled="busy" :aria-pressed="side==='buy'" @click="side='buy'">买入</button>
            <button type="button" :disabled="busy" :aria-pressed="side==='sell'" @click="side='sell'">卖出</button>
          </div>
          <label v-if="!locked">股票代码<input :disabled="busy" v-model.trim="code" maxlength="6" inputmode="numeric" placeholder="六位主板代码"></label>
          <label>限价（元）<input ref="sellPrice" :disabled="busy" v-model.number="price" required type="number" min="0.01" step="0.01"></label>
          <label>手数<input :disabled="busy" v-model.number="lots" required type="number" min="1" max="10000" step="1"></label>
          <button type="button" :disabled="busy || quoting || code.length!==6" @click="reloadQuote++">刷新报价</button>
          <button class="primary" :disabled="busy || !!blocked">{{ matching ? '等待新增成交' : '盘中模拟'+(side==='buy'?'买入':'卖出') }}</button>
        </form>
        <p v-if="quote">{{ quote.name }} · {{ quote.observed?.slice(0,19).replace('T',' ') }} 报价 {{ money(quote.close) }} 元　可卖 {{ holding?.available ?? 0 }} 股　
          {{ shares }} 股 · 委托金额 {{ money(amount) }} 元 · 预计费用 {{ money(estimate) }} 元
          <strong v-if="blocked">{{ blocked }}</strong></p>
        <p v-else-if="problem" role="alert"><strong>{{ problem }}</strong></p>
        <p v-else>{{ quoting ? '正在核验当日报价…' : '输入六位主板代码查询盘中报价。' }}</p>
      </section>
      <section>
        <nav class="workspace-tabs records" aria-label="账户明细">
          <a v-for="(slug, item) in tabs" :key="slug" :href="tabLink(account.id, item)"
            :aria-current="tab===item?'page':undefined">{{ item }}</a>
        </nav>
        <div v-if="tab==='持仓' && !account.holdings.length" class="empty-position" aria-live="polite">
          <ChartNoAxesCombined :size="26"/>
          <strong>当前空仓</strong>
          <p v-if="pending">还有 {{ pending }} 笔待处理委托，请查看委托记录。</p>
          <template v-else-if="flowPlan && status.discovery_enabled">
            <p v-if="!ranking">等待正式排名核验。</p>
            <p v-else-if="ranking.day!==account.day">账户结算日与信号日不一致，请同步日线。</p>
            <p v-else-if="ranking.daily">每日推荐仅供观察，等待正式首名触发模拟核验。</p>
            <p v-else-if="!ranking.items.length">本轮没有入选股，等待下一批信号。</p>
            <p v-else>仅核验 {{ ranking.items[0].name }} {{ ranking.items[0].code }}，成交情况见执行日志。</p>
          </template>
          <p v-else-if="account.auto_intraday && status.discovery_enabled">等待盘中信号，可在执行日志查看核验记录。</p>
        </div>
        <DataList v-else-if="tab==='持仓'" label="持仓" :items="account.holdings" :identify="p=>p.code" :reset="account.id"
          :fields="{股票:p=>p.name, 股数:p=>p.shares, 持有交易日:p=>p.held, 可卖股数:p=>p.available, 成本价:p=>p.cost/p.shares, 估值价:p=>p.close, 市值:p=>p.value, 浮动盈亏:p=>p.pnl, 退出计划:p=>p.exit_plan?.due ?? 0, 形态:p=>pattern(p.closes)?.name}">
          <template #股票="{row}">{{ row.name }} {{ row.code }}</template>
          <template #成本价="{row}">{{ money(row.cost/row.shares) }}</template>
          <template #估值价="{row}">{{ money(row.close) }}</template>
          <template #市值="{row}">{{ money(row.value) }}</template>
          <template #浮动盈亏="{row}"><span :class="tone(row.pnl)">{{ money(row.pnl) }}</span></template>
          <template #退出计划="{row}">
            <template v-if="row.exit_plan">
              智能止盈 · 第 {{ row.exit_plan.due }} 日到期
              <div>{{ row.exit_plan.note }}</div>
            </template>
            <template v-else>手动卖出</template>
          </template>
          <template #形态="{row}">{{ row.suspended ? '停牌' : pattern(row.closes)?.name ?? '数据不足' }} · {{ pattern(row.closes)?.signal ?? '—' }}</template>
          <template #actions="{row}">
            <button aria-haspopup="dialog" @click="review=row.code">持有分析</button>
            <button :disabled="busy || !row.available" @click="sell(row.code)">{{ !row.available && row.locked_today ? '次日可卖' : '盘中卖出' }}</button>
          </template>
        </DataList>
        <DataList v-else-if="tab==='资金记录'" label="资金记录" :items="[...account.ledger].reverse()" :identify="p=>p.day" :reset="account.id"
          :fields="{交易日:p=>p.day, 总资产:p=>p.equity, 现金:p=>p.cash, 市值:p=>p.market}">
          <template #总资产="{row}">{{ money(row.equity) }}</template>
          <template #现金="{row}">{{ money(row.cash) }}</template>
          <template #市值="{row}">{{ money(row.market) }}</template>
        </DataList>
        <div v-else-if="!tickets.length" class="empty-position">
          <ListChecks :size="26"/>
          <strong>暂无{{ tab }}记录</strong>
        </div>
        <DataList v-else :label="tab" :items="tickets" :identify="t=>t.id" :fields="ticketFields" :reset="account.id+tab">
          <template #股票="{row}">{{ row.name }} {{ row.code }}</template>
          <template #方向="{row}">{{ row.side==='buy'?'买入':'卖出' }}</template>
          <template #限价="{row}">{{ row.source==='smart_exit' ? '—' : money(row.limit) }}</template>
          <template #状态="{row}">{{ orderState(row) }}</template>
          <template #成交价="{row}">{{ money(row.price) }}</template>
          <template #费用="{row}">{{ money(row.fee) }}</template>
          <template #已实现盈亏="{row}">{{ money(row.pnl) }}</template>
          <template #actions="{row}"><button v-if="row.state==='pending'" :disabled="busy" @click="processLegacy(row)">撤单</button></template>
        </DataList>
      </section>
      <PanelDialog v-if="reviewed && tab==='持仓'" :title="'持有分析 · '+reviewed.name+' '+reviewed.code"
        :width="820" @close="review=''">
        <p v-if="reviewed.exit_plan">
          智能止盈 · 买入当日记为第 0 日，计划第 {{ reviewed.exit_plan.due }} 日收盘退出。
          {{ reviewed.exit_plan.note }}。
          <template v-if="reviewed.exit_plan.scores">
            延期增益 {{ reviewed.exit_plan.scores.gain.toFixed(3) }} 个百分点，方向评分 {{ reviewed.exit_plan.scores.sign.toFixed(3) }}。
          </template>
        </p>
        <OutlookPanel :code="reviewed.code" :day="account.day" :held="reviewed.held" :pending="!!reviewed.locked_today"/>
      </PanelDialog>
      <section v-if="showOrder && quote">
        <MarketChart live batch="archive" :day="account.day" :code="quote.code"/>
      </section>
    </template>
    <footer v-if="account">
      <details>
        <summary>模拟交易规则与费用</summary>
        仅模拟沪深主板。每手 100 股，买入费率 0.08%，卖出 0.13%，均为研究假设。持仓按最近结算价或本次成交价暂估。
        未模拟排队、部分成交和真实券商费率。涉及除权或昨收异常时暂停结算。
      </details>
    </footer>
  </div>
</template>

<style scoped>
.desk { display:grid; gap:16px; min-width:0; grid-template-columns:minmax(0,1fr) }
.account-bar, .account-tools, form, .order-top, .automation, .links, .plan > div {
  display:flex; align-items:center; flex-wrap:wrap; gap:10px
}
.account-bar svg, .plan span { color:var(--accent) }
.account-tools { gap:8px; margin-left:auto }
.account-tools button { padding:8px 10px; color:var(--nav); font-weight:500 }
.account-tools svg { color:inherit }
.managed-wallet {
  justify-content:space-between; flex-wrap:wrap; gap:12px;
  padding-bottom:18px; margin-bottom:18px; border-bottom:1px solid var(--grid)
}
.managed-wallet p { margin:5px 0 0; font-size:13px; color:var(--muted) }
.manage h3, .panel h2 { margin:0 0 8px; font-size:16px }
.manage .remove { color:var(--red) }
.desk :deep(.dialog-content .outlook) { border:0; padding:0 }
.order-top button { color:var(--accent); margin-left:auto }
.settled, .order-top span, .order p, small, .balances span { color:var(--muted); font-size:13px }
input, select { height:38px; border:1px solid var(--border); padding:0 12px; border-radius:7px; background:var(--panel) }
.automation { border-top:1px solid var(--border); padding:15px 20px; justify-content:space-between; font-size:13px }
.plan { color:var(--nav); line-height:1.75 }
.plan strong { font-size:15px; color:var(--ink) }
.plan span { font-weight:500 }
.plan .paused, .empty-position .paused { color:var(--amber) }
.links { gap:8px }
.links a { display:inline-flex; align-items:center; gap:6px; padding:7px 10px; border:1px solid var(--border); border-radius:7px; color:var(--nav) }
.links a:hover { border-color:var(--accent); color:var(--accent); text-decoration:none }
.replay { background:var(--soft); padding:14px 18px; border-radius:8px; justify-content:space-between; flex-wrap:wrap; gap:12px }
.replay strong { color:var(--accent); font-size:14px }
.replay p { margin:5px 0 0; font-size:13px; line-height:1.7; color:var(--nav) }
.balances { display:grid; grid-template-columns:1.25fr repeat(4,1fr); padding:20px; gap:16px }
.balances div, label { display:grid; gap:5px }
.balances div { min-width:0; overflow-wrap:anywhere }
.balances b { font-size:20px; line-height:32px; font-weight:600 }
.balances div:first-child b { font-size:25px; font-weight:650 }
.balances small { font-size:12px }
.order { padding:18px }
form { align-items:end; margin:14px 0 }
label { color:var(--muted); font-size:13px }
label :is(input,select) { color:var(--ink); width:148px }
.order p { margin-top:10px }
.order strong { margin-inline-start:4px; color:var(--amber) }
.records { margin:0; padding:12px 14px }
.periods [aria-pressed=true] { background:var(--soft); color:var(--accent); font-weight:600 }
.periods button { padding:6px 12px; border:0; background:transparent }
.empty-position { display:grid; gap:7px; text-align:center; justify-items:center; padding:32px 16px 46px; border-top:1px solid var(--border) }
.empty-position svg { color:var(--muted) }
.empty-position strong { font-size:16px; font-weight:600 }
.empty-position p { color:var(--nav); font-size:13px }
footer, details { margin:0 }
summary { background:none; padding:0; font-weight:400 }
@media(max-width:740px) {
  .balances { grid-template-columns:repeat(2,minmax(0,1fr)); padding:16px; gap:14px }
  .balances div { gap:1px }
  .balances div:first-child { grid-column:1/-1 }
  .balances b { font-size:18px; line-height:28px }
  .automation { padding:14px 16px }
  .account-bar { gap:6px }
  .records { padding-inline:8px }
  .empty-position { padding:20px 12px 28px }
  .settled { order:2; width:100% }
  label :is(input,select) { width:130px }
  .account-bar .primary { margin:6px 0 }
}
</style>
