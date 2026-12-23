<script setup lang="ts">
/** 只读首次留存的收盘信号，覆盖率和策略成交分开呈现。 */
import { computed, onMounted, ref } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import DataList from '@/DataList.vue'
import { api, percent, tone } from '@/market'
import { intradayTriggers } from '@/paper'

/** 账户指标已经是百分数。未成交时收益与回撤为空，未平仓时胜率为空。 */
interface Result {
  signals: number
  bought: number
  closed: number
  remaining: number
  total: number | null
  win: number | null
  drawdown: number | null
}
interface Review {
  state: 'waiting' | 'ready' | 'blocked'
  reason: string
  after: string
  through: string | null
  days: number
  covered: number
  missing: number
  late: number
  invalid: number
  flow: Result | null
  discount: Result | null
}
interface Row extends Result {
  name: string
}

const loading = ref(true)
const report = ref<Review>()
const rows = computed<Row[]>(() => {
  const item = report.value
  if (item?.state !== 'ready' || !item.covered || !item.flow || !item.discount) return []
  return [
    { name:intradayTriggers.flow, ...item.flow },
    { name:'普涨低吸', ...item.discount },
  ]
})
const fields = {
  方法: (row: Row) => row.name,
  信号: (row: Row) => row.signals,
  买入: (row: Row) => row.bought,
  平仓与持仓: (row: Row) => row.closed,
  累计净收益: (row: Row) => row.total,
  平仓胜率: (row: Row) => row.win,
  最大回撤: (row: Row) => row.drawdown,
}

async function load() {
  loading.value = true
  try {
    const result = await api<Review>('flow/forward')
    if (!result?.after || !['ready','waiting','blocked'].includes(result.state)) {
      throw new Error('前瞻核验状态不完整')
    }
    if (result.state === 'ready' && (!result.flow || !result.discount || !result.days
        || result.covered + result.missing + result.late + result.invalid !== result.days)) {
      throw new Error('前瞻核验数据不完整')
    }
    report.value = result
  } catch {
    report.value = undefined
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<template>
  <div class="forward" aria-label="前瞻验证" :aria-busy="loading">
    <p v-if="loading" role="status">正在核对首次保存的信号和次日行情…</p>
    <div v-else-if="!report" class="actions">
      <p role="alert">前瞻数据读取失败或不完整。</p>
      <button type="button" @click="load"><RefreshCw :size="15"/>重新读取</button>
    </div>
    <template v-else>
      <div class="window">
        <strong>{{ report.after }} 之后的信号</strong>
        <span v-if="report.through">行情核验至 {{ report.through }}</span>
      </div>
      <template v-if="report.state==='ready'">
        <dl>
          <div>
            <dt>有效快照覆盖率</dt>
            <dd class="main">{{ (100 * report.covered / report.days).toFixed(1) }}%
              <small>{{ report.covered }} / {{ report.days }} 日</small>
            </dd>
          </div>
          <div><dt>缺失</dt><dd>{{ report.missing }} 日</dd></div>
          <div><dt>迟到</dt><dd>{{ report.late }} 日</dd></div>
          <div><dt>核验无效</dt><dd>{{ report.invalid }} 日</dd></div>
        </dl>
        <p v-if="!rows.length" role="status">暂无有效快照，两组均不补录信号。</p>
        <template v-else>
          <p v-if="report.covered < report.days" class="caution">快照覆盖不完整，两组只使用核验通过的日期。</p>
          <DataList label="前瞻账户对照" :items="rows" :fields="fields" :identify="row=>row.name" mobile-sort>
            <template #方法="{row}"><strong :class="{main:row.name===intradayTriggers.flow}">{{ row.name }}</strong></template>
            <template #平仓与持仓="{row}">{{ row.closed }} / {{ row.remaining }}</template>
            <template #累计净收益="{row}"><b :class="tone(row.total)">{{ row.bought ? percent(row.total) : '未买入' }}</b></template>
            <template #平仓胜率="{row}">{{ !row.closed || row.win == null ? '—' : row.win.toFixed(2)+'%' }}</template>
            <template #最大回撤="{row}">{{ row.bought ? percent(row.drawdown) : '—' }}</template>
          </DataList>
        </template>
      </template>
      <p v-else-if="report.state==='blocked'" class="caution" role="alert">{{ report.reason }}</p>
      <p v-else role="status">{{ report.reason }}</p>

      <div class="rules">
        <p>只统计已有次日行情的日期。收盘信号须在次交易日北京时间 09:15 前首次保存，且模型版本通过核验。</p>
        <p>两组只看同一个首名。{{ intradayTriggers.flow }}的限价为前收的 101%，向下取整到分。普涨低吸要求主板上涨占比超过 70%，限价为前收。次日开盘价须低于限价，买不到不递补。</p>
        <p>各用 4 万元单仓，按日线模拟，买入费率 0.08%，卖出费率 0.13%。按 5 日规则动态退出，强势可延至 8 日。持仓按扣费后估值计入收益，胜率只计平仓。</p>
        <p><strong>{{ rows.length && rows.every(row=>row.closed>=40) ? '两组均已平仓至少 40 笔，可复核。' : '两组各平仓满 40 笔后复核。' }}</strong>验证结果不会自动更改个人模拟盘。</p>
      </div>
    </template>
  </div>
</template>

<style scoped>
.forward { font-size:14px; line-height:1.7; color:var(--nav) }
.window,.actions { display:flex; align-items:center; gap:5px 12px; flex-wrap:wrap; justify-content:space-between }
.window { margin-bottom:10px }
.window span,.rules,dt,small { color:var(--muted); font-size:13px }
strong,dd { color:var(--ink); font-weight:600 }
.main { color:var(--accent) }
.caution { color:var(--amber); margin-bottom:10px }
dl { display:grid; grid-template-columns:2fr 1fr 1fr 1fr; padding:12px 16px; gap:10px; margin:0 0 12px; background:var(--tint); border-radius:8px }
dd { margin:0; font-size:17px }
small { font-weight:400; white-space:nowrap; margin-left:4px }
.rules { display:grid; gap:5px; margin-top:13px; padding-top:12px; border-top:1px solid var(--grid) }
@media(max-width:600px) {
  .forward { font-size:13px }
  dl { grid-template-columns:repeat(3,1fr); padding:10px 12px; gap:6px }
  dl div:first-child { grid-column:1/-1; display:flex; flex-wrap:wrap; gap:4px 8px; align-items:center }
  dd { font-size:15px }
}
</style>
