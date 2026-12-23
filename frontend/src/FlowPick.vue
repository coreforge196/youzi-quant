<script setup lang="ts">
/** 用最后核验的日线显示首选和空仓理由。盘中执行仍需账户计划与最新报价。 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { CalendarClock, ChartCandlestick, ChartNoAxesColumn, CircleHelp, Database, RefreshCw, Wallet } from 'lucide-vue-next'
import type { Status } from '@/market'
import { flowRules, flowWindow } from '@/paper'
import DailyPicks from '@/DailyPicks.vue'
import AllRecommendations from '@/AllRecommendations.vue'
import FlowCandidates from '@/FlowCandidates.vue'
import PanelDialog from '@/PanelDialog.vue'
import PatternReview from '@/PatternReview.vue'
import { dailyStocks, type OfficialStock, officialStocks, loadCandidates, loadFlow, type FlowSignal, type FlowCandidate, type WavePreview, type FocusBoard } from '@/flow'

const props = defineProps<{ status: Status, running?: boolean }>()
defineEmits<{ update: [] }>()
const signal = ref<FlowSignal>()
const daily = ref<OfficialStock[]>([])
const loading = ref(false)
const candidates = ref<FlowCandidate[]>()
const sectorRule = ref<{ floor: number, paused: boolean }>()
/** 按当日模型实际使用的行业门槛逐步计数，试算缺失不能计为零。 */
const sectorReview = computed(() => {
  const rows = candidates.value
  const rule = sectorRule.value
  if (!rule || !rows || rows.some(row => !row.sector_stage)) return null
  const qualified = rows.filter(row => row.sector_stage !== 'outside')
  return {
    ...rule,
    trend: rows.filter(row => row.trend).length,
    weakCount: rows.filter(row => row.weak_watch).length,
    qualified,
    passed: qualified.every(row => row.review_positive != null)
      ? qualified.filter(row => row.review_positive).length : null
  }
})
const waves = ref<WavePreview>()
const focus = ref<FocusBoard>()
const poolError = ref('')
const watchCount = computed(() => candidates.value?.filter(row => row.state === 'watch').length ?? 0)
/** 只在原正式入围股里按原名次取研究首名，观察或未通过的股票不能补位。 */
const strength = computed(() => {
  if (signal.value?.strategy === 'fill') return null
  const rows = candidates.value
  if (!rows?.some(row => row.strength != null)) return null
  const matched = rows.filter(row => row.strength?.matched)
  const eligible = matched.filter(row => row.state === 'eligible' && row.rank != null)
  const first = eligible.sort((a,b) => a.rank! - b.rank!)[0]
  const observed = matched.filter(row => row.state === 'watch')
  return { count:matched.length, eligible:eligible.length, first, watchCount:observed.length, example:observed[0] }
})
const strongCount = computed(() => candidates.value?.filter(row => row.trend && row.sector != null && row.sector > .5).length)
const positiveCount = computed(() => candidates.value?.filter(row => row.growth != null && row.growth > 0).length)
const eligibleCount = computed(() => candidates.value?.filter(row => row.state === 'eligible').length ?? signal.value?.eligible)
const reasonText = computed(() => (pick.value?.reason || signal.value?.reason)?.replace('，本轮空仓', '。'))
const decision = computed(() => {
  if (poolError.value || !signal.value?.ready) return '暂停展示推荐'
  if (loading.value) return '正在核对观察名单…'
  return watchCount.value ? watchCount.value + ' 只可观察，暂无买入信号' : '本次无入选'
})
const failed = ref(false)
const expanded = ref(false)
const reviewing = ref(false)
const pick = computed(() => !poolError.value && signal.value?.ready && signal.value.day ? signal.value.pick : null)
const breadth = computed(() => signal.value?.ready && signal.value.breadth != null
  ? signal.value.breadth * 100 : undefined)
const plan = computed(() => {
  if (!signal.value?.accounts.length) return '尚未绑定模拟账户'
  if (props.status.discovery_enabled === false) return '盘中发现未开启，计划已暂停'
  if (!signal.value.ready) return '等待数据核验，暂停买入'
  if (!pick.value) return '本轮信号不会触发买入'
  return '下一交易日 ' + flowWindow + ' 核验买入' + (signal.value.exit_policy ? '，新仓按智能止盈退出' : '，卖出需手动操作')
})
const updating = computed(() => props.status.jobs.some(job =>
  (job.kind === 'increment' || job.kind === 'daily') && job.state === 'running'
))

let disposed = false
let refreshAfterLoad = false
async function refresh() {
  if (loading.value) {
    refreshAfterLoad = true
    return
  }
  loading.value = true
  failed.value = false
  signal.value = undefined
  candidates.value = undefined
  sectorRule.value = undefined
  daily.value = []
  waves.value = undefined
  focus.value = undefined
  poolError.value = ''
  expanded.value = false
  try {
    const next = await loadFlow()
    if (disposed) return
    if (next.model !== 'flow' || !Array.isArray(next.accounts)) throw new Error('缺少量价数据')
    signal.value = next
    if (next.ready && next.day) {
      try {
        const pool = await loadCandidates()
        if (!pool.ready) {
          poolError.value = pool.reason || '明细未通过核验，请刷新。'
        } else if (pool.day !== next.day || pool.omitted < 0 || pool.items.length + pool.omitted !== next.candidates) {
          poolError.value = '候选与当前信号日期或数量不一致，请刷新。'
        } else if (next.pick && (pool.items[0]?.code !== next.pick.code || pool.items[0]?.state !== 'eligible'
            || pool.items[0]?.rank !== 1)) {
          poolError.value = '候选与已保存首名不一致，请刷新。'
        } else {
          if (next.strategy==='fill') officialStocks(next,pool.items.filter(row=>row.state==='eligible'))
          daily.value = dailyStocks(next,pool.items)
          const checks=new Map(next.ranking?.map(r=>[r.code,r.setup]))
          candidates.value = pool.items.map(r=>({...r,setup:checks.get(r.code)}))
          if (next.branch === 'sector' && pool.sector_floor != null && pool.sector_paused != null) {
            sectorRule.value = { floor: Number((pool.sector_floor * 100).toFixed(2)), paused: pool.sector_paused }
          }
          waves.value = pool.waves ?? undefined
          focus.value = pool.focus ?? undefined
        }
      } catch {
        poolError.value = '候选明细暂时无法加载，请刷新重试。'
      }
    }
  } catch {
    failed.value = true
  } finally {
    loading.value = false
    if (refreshAfterLoad) {
      refreshAfterLoad = false
      void refresh()
    }
  }
}

onMounted(refresh)
onUnmounted(() => {
  disposed = true
  refreshAfterLoad = false
})
// 状态定时刷新时不重跑评分。日线更新完成或进入新收盘日才主动重读。
watch(updating, (active, previous) => { if (previous && !active) void refresh() })
watch(() => props.status.market_cutoff, (day, previous) => {
  if (day && previous && !updating.value) void refresh()
})
</script>

<template>
  <section class="flow-pick" aria-label="逆势补位" :aria-busy="loading">
    <div class="topline">
      <h2><ChartNoAxesColumn :size="18"/>{{ signal?.strategy_name ?? '逆势补位' }}</h2>
      <time v-if="signal?.day" :datetime="signal.day">{{ signal.day }} 收盘</time>
      <div class="tools-right">
        <button v-if="signal" aria-haspopup="dialog" :aria-expanded="expanded" @click="expanded=true">
          <CircleHelp :size="15"/>选股规则
        </button>
        <button aria-haspopup="dialog" @click="reviewing=true">
          <ChartNoAxesColumn :size="15"/>方法回测
        </button>
        <button :disabled="loading" aria-label="刷新逆势补位" title="刷新逆势补位" @click="refresh">
          <RefreshCw :size="15"/>{{ failed ? '重试' : '刷新' }}
        </button>
      </div>
    </div>
    <div class="decision">
      <div aria-live="polite" class="outcome">
        <p v-if="loading">正在核验收盘数据…</p>
        <p v-else-if="failed" role="alert">读取逆势补位失败，请检查本地服务后重试。</p>
        <template v-else-if="signal">
          <template v-if="strength">
            <div class="strength-overview">
              <span>强势蓄势 <b>{{ strength.count }}</b> 只</span>
              <span>其中正式入选 <b>{{ strength.eligible }}</b> 只</span>
            </div>
            <div v-if="strength.first" class="stock">
              <strong>{{ strength.first.name }}</strong>
              <span>{{ strength.first.code }}</span>
              <span>强势首名 · 原量价第 {{ strength.first.rank }} 名</span>
              <a :href="'#quotes?code='+strength.first.code+'&day='+signal.day">查看行情</a>
            </div>
            <template v-else-if="!pick && strength.example">
              <strong>{{ strength.watchCount }} 只强势股仅观察</strong>
              <div class="stock watch-example">
                <span>暂无正式入选的强势股</span>
                <span>{{ strength.example.name }} · {{ strength.example.code }}</span>
                <a :href="'#quotes?code='+strength.example.code+'&day='+signal.day">查看行情</a>
              </div>
            </template>
            <strong v-else>暂无正式入选的强势股</strong>
            <p v-if="pick && strength.first?.code!==pick.code">
              原量价首名 <a :href="'#quotes?code='+pick.code+'&day='+signal.day">{{ pick.name || pick.code }}</a>
              {{ candidates?.[0].strength ? '未满足强势条件' : '缺少强势数据' }}。模拟计划仍按原量价首名执行。
            </p>
            <p v-else-if="pick">与原量价首名一致。强势筛选不改变模拟计划。</p>
            <p v-else>{{ reasonText }} 仅观察和未通过的股票不参与模拟买入。</p>
          </template>
          <div v-else-if="pick" class="stock">
            <span v-if="waves">模拟核验首名</span>
            <strong>{{ pick.name || pick.code }}</strong>
            <span v-if="pick.name">{{ pick.code }}</span>
            <span>收盘 {{ pick.price.toFixed(2) }} 元</span>
            <span>第 1 名，共 {{ eligibleCount }} 只入选</span>
          </div>
          <div v-else-if="daily.length" class="stock">
            <span>每日观察 · 第 1 名</span>
            <strong>{{ daily[0].name }}</strong>
            <span>{{ daily[0].code }} · 收盘 {{ daily[0].price.toFixed(2) }} 元</span>
            <a :href="'#quotes?code='+daily[0].code+'&day='+signal.day">查看行情</a>
          </div>
          <strong v-else-if="signal.daily_reason">{{ signal.daily_reason }}</strong>
          <strong v-else-if="waves?.ready">正式入选 0 只 · 本轮不自动买入</strong>
          <strong v-else :class="{ caution: !signal.ready }">{{ decision }}</strong>
          <p v-if="pick && signal.ranking?.[0]?.setup" class="caution">{{ signal.ranking[0].setup }}</p>
          <p v-if="daily.length">正式入选 0 只，{{ daily.length }} 只候选仅供观察，本轮不自动买入。<br/>{{ reasonText }}。</p>
          <p v-else-if="!strength && !poolError">{{ reasonText }}</p>
          <template v-if="signal.ready && sectorReview && candidates">
            <p class="funnel">
              初筛 {{ signal.candidates }} 只<template v-if="candidates.length < signal.candidates">，排除风险或非在市等 {{ signal.candidates - candidates.length }} 只</template>，趋势达标 {{ sectorReview.trend }} 只，其中行业上涨占比达到 {{ sectorReview.floor }}% 的有 {{ sectorReview.qualified.length }} 只。
              <a v-if="sectorReview.qualified.length === 1" :href="'#quotes?code='+sectorReview.qualified[0].code+'&day='+signal.day">{{ sectorReview.qualified[0].name }} · {{ sectorReview.qualified[0].code }}</a>
            </p>
            <p v-if="sectorReview.paused && sectorReview.qualified.length" class="funnel">
              <template v-if="sectorReview.passed != null">仅放宽主板门槛试算，周、月扣费净增长预测同时为正的有 {{ sectorReview.passed }} 只。试算不参与排名。</template>
              <template v-else>放宽主板门槛的试算暂不可用。</template>
            </p>
            <p v-else-if="!sectorReview.paused" class="funnel">周、月扣费净增长预测同时为正的有 {{ eligibleCount }} 只。</p>
            <p v-if="waves && sectorReview.weakCount" class="funnel">另有 {{ sectorReview.weakCount }} 只符合逆势量价条件，可在「弱市观察」查看。</p>
          </template>
          <p v-else-if="signal.ready && candidates" class="funnel">
            初筛 {{ signal.candidates }} 只，<template v-if="candidates.length < signal.candidates">排除风险或非在市等 {{ signal.candidates - candidates.length }} 只，</template>行业和趋势通过 {{ strongCount }} 只，<template v-if="signal.strategy === 'fill'">正式入选 {{ eligibleCount }} 只。</template><template v-else>预测扣费净增长为正 {{ positiveCount }} 只。</template>
          </p>
          <a v-if="pick && !strength" class="action primary" :href="'#quotes?code='+pick.code+'&day='+signal.day">
            <ChartCandlestick :size="16"/>查看行情
          </a>
          <div v-else-if="!signal.ready" class="recovery">
            <button class="action primary" :disabled="running" @click="$emit('update')">更新日线</button>
            <a href="#quotes?tab=data">检查行情数据</a>
          </div>
        </template>
      </div>
      <div class="breadth" v-if="breadth != null">
        <div><span>主板上涨占比</span><b>{{ breadth.toFixed(2) }}%</b></div>
        <div class="track">
          <progress :value="breadth" max="100" aria-label="主板上涨占比"/>
        </div>
        <div class="scale"><span>0%</span><span>{{ signal?.strategy === 'fill' ? (sectorReview?.paused ? '低于 30% · 暂停补位' : signal.branch === 'sector' ? '行业补位' : '强中择优') : '入选须超过 50%' }}</span><span>100%</span></div>
      </div>
    </div>
    <PatternReview v-if="reviewing" :backtest="signal?.backtest" @close="reviewing=false"/>
    <PanelDialog v-if="signal && expanded" title="逆势补位选股规则" @close="expanded=false">
      <div class="explanation">
        <h3>初筛范围</h3>
        <p>沪深主板 1～10 元，当日涨跌不超过 3%，近五日涨幅不超过 5%。成交额至少 5,000 万元，当日成交量不超过前五日均量的 1.2 倍。另核对上市时间、连续行情、风险和近期高点。</p>
        <h3>哪些股票会入选</h3>
        <template v-if="signal.strategy === 'fill'">
          <p>没有正式入选时，每日推荐最多展示 5 只。近 20 日至少 2 天涨幅达 3% 且成交额过亿、20 日涨幅非负、上涨日成交额占比过半、当日成交额至少 1 亿的股票优先。组内按模型分、成交额降序和代码升序排列。</p>
          <p>每日排名只作比较。历史模拟中，强制买入补充首名降低了胜率，扩大了最大回撤。</p>
          <p>当前统一使用逆势补位。主板上涨占比超过 50% 时，本季度用强中择优。行业上涨过半、趋势达标、预测扣费净增长为正的强势股按模型得分排序。</p>
          <p>主板上涨占比为 30%～50% 时，行业上涨占比须达到 65%，且领先主板至少 20 个百分点。趋势达标后，周、月扣费净增长预测均须为正，按较低的一项排序。主板上涨不足 30% 时空仓。</p>
        </template>
        <p v-else>行业上涨占比超过 50%、四项趋势至少通过三项且预测扣费净增长为正，按量价得分排名。主板上涨占比也超过 50% 时正式入选，否则只列入观察。排序模型主要在强市样本上训练，弱市排名只用于比较，不代表预期收益率。</p>
        <template v-if="strength">
          <h3>强势蓄势</h3>
          <p>筛选近 20 日反复走强、出现放量、距高点不远且涨幅在行业前 30% 的股票。点「分析」查看各项门槛。强势首名只在正式入选股中按原量价顺序选取，仅供研究，不改变模拟计划。量价特征不能证明具体游资参与。</p>
        </template>
        <template v-if="waves">
          <h3>资金活跃度</h3>
          <p>近 20 日至少两次涨幅达 3% 且成交过亿，近 15 日至少一次强势日成交额达到前五日均值的 1.5 倍，涨幅处于行业前 30%。同时检查均线、回撤和涨幅，避免追高。</p>
          <p>近 5 日日均至少 2 亿，至少 3 日成交过亿，至少 1 次强势日，上涨日成交额占比至少 55%。行业上涨达到 60% 且强于主板时优先，主板过半并有积极标题才标为多项共振。个股风险或澄清排在末尾。新闻按查看时间更新，不参与历史回测。</p>
          <h3>研究观察如何筛选</h3>
          <p>独立筛选 1～10 元的在市主板股，连续可比至少 60 日，成交额至少 5000 万元，当日涨幅低于 5%，五日涨幅不超过 8%。行业上涨占比用于衡量板块强度。</p>
          <p>潜龙蓄势看绿柱连续缩短、缩量和均线靠拢。龙回头看回踩后站上五日线、再次金叉和行业上涨过半。主升引擎看放量突破、行业强度和历史强势日。</p>
          <p>各形态命中都展示，研究模型按同日相对分排序。{{ waves.trained_through ? '训练样本结算至 '+waves.trained_through+'。' : '' }}三种形态均未通过跨期验证，不会单独触发下单。</p>
        </template>
        <h3>怎么看因子</h3>
        <p>在候选列表点开个股，可查看各项因子对当日排序的影响。七日窄幅、缩量蓄势、十日线回踩用于观察形态，不改变排名和买入条件。</p>
        <h3>模拟买入</h3>
        <p>{{ flowRules }}</p>
        <p v-if="signal.exit_policy">买入日记为第 0 日。第 4 日收盘浮盈达到 4%，且延期增益和方向两项评分均为正，才从第 5 日延至第 8 日收盘退出。收盘亏损达 3%，或盈利峰值达 6% 后从峰值回撤 3%，优先在下一可卖开盘退出。</p>
        <div class="facts">
          <span v-if="signal.quarter">{{ signal.quarter }} 模型</span>
          <span v-if="signal.trained_through">训练数据截至 {{ signal.trained_through }}</span>
          <span v-if="signal.industry_as_of">行业快照 {{ signal.industry_as_of }}</span>
        </div>
      </div>
    </PanelDialog>
    <div v-if="signal" class="account-row">
      <div class="binding">
        <a v-for="account in signal.accounts" :key="account" :href="'#paper?account='+account">
          <Wallet :size="16"/>模拟账户 {{ account }}
        </a>
        <span v-if="signal.accounts.length && status.discovery_enabled && signal.ready" class="mode">单股全仓</span>
        <span>{{ plan }}</span>
        <span v-if="signal.exit_policy && !pick">收盘选股，智能止盈只管理新开模拟仓的退出。</span>
      </div>
      <a class="action" href="#tasks"><CalendarClock :size="15"/>模拟计划</a>
    </div>
  </section>
  <div v-if="signal?.ready" class="feed">
    <a href="#quotes?tab=data"><Database :size="14"/>沪深日线</a>
    <span>{{ signal.day }} 已核验</span>
    <button :disabled="running" @click="$emit('update')">{{ updating ? '更新中…' : '更新日线' }}</button>
  </div>
  <p v-if="poolError" role="alert" class="notice warn">{{ poolError }}</p>
  <p v-else-if="signal?.ready && loading" role="status" class="empty">正在核对个股条件…</p>
  <AllRecommendations v-else-if="signal?.ready && signal.day && candidates && waves" :key="signal.day" :day="signal.day" :rows="candidates" :waves="waves" :focus="focus"  :daily="daily" :golden="signal.golden" :golden-error="signal.golden_error">
    <FlowCandidates start-all :rows="candidates" :branch="signal.branch" :day="signal.day" :breadth="signal.breadth"/>
  </AllRecommendations>
  <DailyPicks v-if="!waves && signal?.day && daily.length" :day="signal.day" :rows="daily"/>
  <FlowCandidates v-if="!waves && signal?.ready && signal.day && candidates" :key="signal.day" :rows="candidates" :branch="signal.branch" :day="signal.day" :breadth="signal.breadth"/>
</template>

<style scoped>
.flow-pick { color:var(--nav); --pad:clamp(18px,2.6vw,38px) }
.topline, .tools-right, .stock, .binding, .account-row, .facts, .feed, .recovery {
  display:flex; align-items:center; flex-wrap:wrap; gap:10px 16px
}
.topline, .account-row { padding:16px var(--pad) }
.topline { border-bottom:1px solid var(--grid) }
.topline h2, strong { color:var(--ink) }
.topline svg, .binding svg { color:var(--accent) }
time, .tools-right, .feed { color:var(--muted); font-size:13px }
.tools-right { margin-left:auto }
.tools-right button { padding:6px 0; gap:6px }
.tools-right button:hover { color:var(--accent) }
.decision { padding:clamp(22px,2.3vw,36px) var(--pad); display:grid; align-items:center;
  grid-template-columns:minmax(0,1fr) minmax(220px,34%); gap:34px }
.outcome { grid-column:1/-1; overflow-wrap:anywhere }
.outcome:has(+.breadth) { grid-column:auto }
.outcome strong { font-size:clamp(23px,2.4vw,31px); font-weight:650; line-height:1.35 }
.outcome p { line-height:1.75; margin-top:9px; max-width:40em }
.strength-overview { display:flex; gap:5px 16px; flex-wrap:wrap; font-size:14px; margin-bottom:8px }
.watch-example { margin-top:8px; gap:5px 12px }
.watch-example span:first-child { color:var(--muted) }
.strength-overview b { color:var(--accent); font-weight:650 }
.outcome .caution { color:var(--amber) }
.recovery, .outcome > a { margin-top:16px }
.breadth > div { display:flex; justify-content:space-between; align-items:baseline }
.breadth b { font-size:21px; color:var(--ink) }
.track { position:relative; margin:13px 0 }
.track::after { content:''; position:absolute; left:50%; top:-4px; height:16px; border-left:2px solid var(--ink) }
progress { appearance:none; display:block; border:0; height:8px; width:100%; border-radius:6px; overflow:hidden; background:var(--grid) }
progress::-webkit-progress-bar { background:var(--grid) }
progress::-webkit-progress-value { background:var(--accent); border-radius:6px }
progress::-moz-progress-bar { background:var(--accent) }
.scale { color:var(--muted); font-size:12px; position:relative }
.scale span:nth-child(2) { position:absolute; left:50%; transform:translateX(-50%); white-space:nowrap }
.explanation { line-height:1.8; display:grid; gap:6px; color:var(--nav) }
.explanation h3 { margin:12px 0 0; color:var(--ink); font-size:15px }
.explanation h3:first-child { margin-top:0 }
.facts { margin-top:10px; font-size:12px; gap:4px 14px; border-top:1px solid var(--grid); padding-top:12px }
.funnel { color:var(--muted); font-size:13px }
.facts:last-child { color:var(--muted) }
.account-row { border-top:1px solid var(--grid); justify-content:space-between; font-size:13px }
.binding { flex:1; min-width:180px; gap:8px 14px }
.binding a, .feed a, .action { display:inline-flex; align-items:center; gap:7px }
.binding a { font-size:14px; font-weight:600 }
.mode { color:var(--nav) }
.action { padding:8px 14px; border:1px solid var(--border); border-radius:7px; color:var(--nav); font-weight:500 }
.action:hover { text-decoration:none; border-color:var(--accent); color:var(--accent) }
.primary, .primary:hover { background:var(--button); color:white; border-color:var(--button) }
.feed { margin-top:15px; font-size:13px; gap:10px }
.feed a { color:inherit }
.feed button { color:var(--accent) }
@media(max-width:750px) {
  .decision { grid-template-columns:1fr; gap:24px }
  .topline, .account-row { padding-block:12px }
  .binding span:last-child { width:100% }
}
@media(max-width:470px) {
  .topline { gap:3px 12px }
  time { order:3; width:100% }
  .tools-right { gap:12px }
  .account-row { align-items:flex-start }
  .binding { min-width:150px; gap:6px }
  .mode { font-size:12px }
  .action { padding:7px 10px }
}
</style>
