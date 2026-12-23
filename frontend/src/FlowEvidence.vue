<script setup lang="ts">
/** 用该信号日的实际输入拆解入选依据，未评分不按零处理。 */
import { computed, ref } from 'vue'
import { ArrowUpRight, Check, Minus } from 'lucide-vue-next'
import PanelDialog from '@/PanelDialog.vue'
import FlowPatterns from '@/FlowPatterns.vue'
import FactorAttribution from '@/FactorAttribution.vue'
import type { FlowCandidate } from '@/flow'
import { percent, tone } from '@/market'

const props = defineProps<{
  /** 所选行及对应收盘日，与列表共享同一批次。 */
  branch?: 'strength' | 'sector'
  row: FlowCandidate
  day: string
  /** 主板上涨比例和本行分组名称。 */
  breadth: number | null
  state: string
}>()
defineEmits<{ close: [] }>()
const strength = computed(() => props.row.strength)
const tab = ref<'selection' | 'strength' | 'patterns' | 'factors'>(strength.value?.matched ? 'strength' : 'selection')
const checks = ['10 日均线高于 20 日均线', '10 日均线较四日前上升超 1%，20 日均线同步上行',
  '收盘价高于 20 日均线', '当日最高价达到近 20 日最高价的 99%']
const result = computed(() => {
  const row = props.row
  if (row.state === 'filtered') return row.reason
  if (row.state === 'watch' && props.branch) return row.reason
  if (row.state === 'watch') return '个股和行业条件通过，主板上涨占比未过半。弱市排名只供观察，不会自动买入。'
  return row.rank === 1 ? '正式入选。启用模拟计划后，下一交易日还需核验报价、资金和持仓。'
    : '正式入选。单股全仓计划只核验第一名，其他股票不递补。'
})
function share(value: number | null) {
  return value == null ? '缺少数据' : (value * 100).toFixed(2) + '%'
}
</script>

<template>
  <PanelDialog :title="row.name+' · '+row.code" :width="590" @close="$emit('close')">
    <nav class="workspace-tabs" aria-label="个股分析视图">
      <button type="button" :aria-pressed="tab==='selection'" @click="tab='selection'">选股依据</button>
      <button v-if="strength" type="button" :aria-pressed="tab==='strength'" @click="tab='strength'">强势蓄势</button>
      <button type="button" :aria-pressed="tab==='factors'" @click="tab='factors'">评分因子</button>
      <button type="button" :aria-pressed="tab==='patterns'" @click="tab='patterns'">形态因子</button>
    </nav>
    <div class="evidence">
      <div class="summary-line">
        <b :class="row.state">{{ tab==='patterns' || tab==='strength' ? '量价筛选 · ' : '' }}{{ state }}</b>
        <span v-if="row.rank">{{ branch ? '策略' : '量价' }}第 {{ row.rank }} 名</span>
        <time :datetime="day">{{ day }} 收盘</time>
      </div>
      <FlowPatterns v-if="tab==='patterns'" :row="row"/>
      <FactorAttribution v-else-if="tab==='factors'" :row="row" :day="day" :score-name="branch ? '策略分' : undefined"/>
      <template v-else-if="tab==='strength' && strength">
        <div class="breakdown">
          <h3>强势蓄势</h3>
          <strong :class="{weak:!strength.matched}">{{ strength.matched ? '满足' : '未满足' }}</strong>
        </div>
        <p v-if="strength.failed.length" class="failures">{{ strength.failed.join('、') }}</p>
        <!-- 可比行情要求成交额为正。缺少连续行情时不展示后端的占位零值。 -->
        <dl v-if="strength.amount5 > 0" class="measurements">
          <div><dt>20 日强势日</dt><dd>{{ strength.active_days }} 天</dd></div>
          <div><dt>15 日放量强势日</dt><dd>{{ strength.burst_days }} 次</dd></div>
          <div><dt>5 日平均成交额</dt><dd>{{ strength.amount5.toFixed(2) }} 亿元</dd></div>
          <div><dt>距 20 日最高收盘回落</dt><dd>{{ share(strength.distance) }}</dd></div>
          <div><dt>20 日涨跌</dt><dd :class="tone(strength.return20)">{{ percent(strength.return20*100) }}</dd></div>
          <div><dt>同行涨幅排名</dt><dd>{{ strength.industry_rank == null ? '暂无排名' : strength.industry_rank+' / '+strength.industry_size }}</dd></div>
        </dl>
        <div class="breakdown"><h3>判断条件</h3></div>
        <p>近 20 日至少 2 天涨幅达到 3% 且成交额至少 1 亿元。近 15 日至少 1 个强势日的成交额达到此前 5 日均额的 1.5 倍。近 5 日平均成交额至少 1 亿元。</p>
        <p>收盘价和 5 日均价均不低于 20 日均价，距 20 日最高收盘回落不超过 8%。20 日涨幅为 0～20%，当日涨幅低于 3%，近 5 日沿用初筛上限 5%。</p>
        <p>按 20 日涨幅排在行业前 30%，可比同行至少 6 只，含自身，同涨幅并列。本次可比 {{ strength.industry_size }} 只。</p>
        <template v-if="strength.public_buy_days !== undefined">
          <div class="breakdown">
            <h3>20 日活跃营业部买入上榜</h3>
            <strong v-if="strength.public_buy_days === null" class="weak">资料不全</strong>
            <strong v-else-if="strength.public_buy_days === 0" class="weak">未见记录</strong>
            <strong v-else>{{ strength.public_buy_days }} 天</strong>
          </div>
          <p class="aside">公开上榜资料可能晚于信号日入库，仅供当前复核，不参与当时选股，也不影响排序。未见记录不代表营业部不看好这只股票。</p>
        </template>
        <p class="aside">强势蓄势只反映历史量价，不能证明具体游资参与。{{ result }}</p>
      </template>
      <template v-else>
        <p>{{ result }}</p>
        <dl class="measurements">
          <div><dt>收盘价</dt><dd>{{ row.price.toFixed(2) }} 元</dd></div>
          <div><dt>近五日涨跌</dt><dd :class="tone(row.change5)">{{ percent(row.change5*100) }}</dd></div>
          <div><dt>当日量 / 前五日均量</dt><dd>{{ row.multiple.toFixed(2) }} 倍</dd></div>
          <div><dt>距前 20 日最高收盘</dt><dd>{{ percent(row.peak*100) }}</dd></div>
          <div><dt>相对 20 日均线</dt><dd>{{ percent(row.ma20*100) }}</dd></div>
          <div><dt>预测扣费净增长</dt><dd>{{ row.growth == null ? '未评分' : row.growth > 0 ? '为正' : '未超过零' }}</dd></div>
        </dl>
        <div class="breakdown">
          <h3>市场与行业</h3><span>{{ branch === 'sector' ? '主板 30%～50%，行业至少 65% 且领先 20 个百分点' : '两项均须超过 50%' }}</span>
        </div>
        <div v-for="item in [{name:'主板上涨占比', value:breadth}, {name:'同行业上涨占比', value:row.sector}]" :key="item.name" class="evidence-line">
          <span>{{ item.name }}</span>
          <strong :class="{weak:item.value == null || (branch === 'sector' ? (item.name === '主板上涨占比' ? item.value < .3 : item.value < Math.max(.65, (breadth ?? 0) + .2) - 1e-7) : item.value <= .5)}">{{ share(item.value) }}</strong>
        </div>
        <div class="breakdown">
          <h3>趋势确认</h3>
          <span v-if="row.checks">满足 {{ row.checks.filter(Boolean).length }} 项，至少需要 3 项</span>
        </div>
        <template v-if="row.checks">
          <div v-for="(label, i) in checks" :key="label" class="evidence-line">
            <span>{{ label }}</span>
            <strong :class="{weak:!row.checks[i]}">
              <component :is="row.checks[i] ? Check : Minus" :size="15"/>{{ row.checks[i] ? '通过' : '未过' }}
            </strong>
          </div>
        </template>
        <p v-else>连续行情不足 24 日，无法判断。</p>
      </template>
    </div>
    <template #footer>
      <a :href="'#quotes?code='+row.code+'&day='+day">查看日 K 与买点分析<ArrowUpRight :size="16"/></a>
    </template>
  </PanelDialog>
</template>

<style scoped>
.workspace-tabs { margin-bottom:10px }
.aside { font-size:13px; color:var(--muted) }
.failures { color:var(--amber) }
.evidence { color:var(--nav); font-size:14px }
.summary-line,.breakdown,.evidence-line,strong,a { display:flex; align-items:center; gap:8px }
.summary-line { flex-wrap:wrap; gap:7px 12px }
.summary-line b { font-size:16px; color:var(--accent) }
.summary-line b:not(.eligible), strong.weak { color:var(--amber) }
time { margin-left:auto }
time,.breakdown span,dt { color:var(--muted); font-size:13px }
p { margin:8px 0 14px; line-height:1.7 }
.measurements { display:grid; grid-template-columns:repeat(3,1fr); gap:12px; margin:0; padding:15px; border-radius:8px; background:var(--tint); color:var(--ink) }
dd { font-weight:600; margin:3px 0 0; font-size:16px }
.breakdown, .evidence-line { justify-content:space-between; gap:12px; padding-block:5px }
.breakdown { border-bottom:1px solid var(--grid); margin:12px 0 5px }
h3 { font-size:15px; color:var(--ink); margin:0 }
strong { color:var(--accent); font-weight:500; flex:none; gap:4px }
a { color:white; background:var(--button); border-radius:7px; padding:9px 14px; font-size:14px }
a:hover { text-decoration:none; filter:brightness(1.08) }
@media(max-width:520px) {
  .workspace-tabs { gap:3px }
  .workspace-tabs button { font-size:12px; padding-inline:5px }
  .measurements { grid-template-columns:repeat(2,1fr); gap:10px; padding:12px }
  .evidence { font-size:13px }
  time,dt,.breakdown span { font-size:12px }
}
</style>
