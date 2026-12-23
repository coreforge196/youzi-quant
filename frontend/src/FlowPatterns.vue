<script lang="ts">
import type { PatternKey } from '@/flow'

/** 列表、筛选和详情共用形态名称，原文仅作为各项本地规则的参考。 */
export const communityPatterns = {
  nr7: {
    name: '七日窄幅',
    url: 'https://chartschool.stockcharts.com/table-of-contents/trading-strategies-and-models/trading-strategies/narrow-range-day-nr7',
  },
  contraction: {
    name: '缩量蓄势',
    url: 'https://traderlion.com/technical-analysis/volatility-contraction-pattern/',
  },
  pullback: {
    name: '十日线回踩',
    url: 'https://m.tgb.cn/a/2rQNpJXUUd1',
  },
} satisfies Record<PatternKey, {name:string, url:string}>
</script>

<script setup lang="ts">
/** 直接展示后端按未舍入数据判定的形态，避免在前端用格式化数值重复判断。 */
import { computed } from 'vue'
import { ArrowUpRight, Check, Minus } from 'lucide-vue-next'
import type { FlowCandidate } from '@/flow'

const props = defineProps<{ row: FlowCandidate }>()
const evidence = computed(() => props.row.patterns)
const compact = new Intl.NumberFormat('zh-CN', { minimumFractionDigits:2, maximumFractionDigits:3 })
// 接近阈值或两段波幅几乎相等时，多保留小数，避免显示结果与判定方向相反。
function volume(value: number) {
  const rounded = compact.format(value)
  return value !== 1 && rounded === '1.00' ? value.toFixed(8) : rounded
}
const ranges = computed(() => {
  const values = evidence.value?.ranges ?? []
  const rounded = values.map(value => (value * 100).toFixed(2))
  const close = new Set(rounded).size !== new Set(values).size
  return values.map(value => (value * 100).toFixed(close ? 5 : 2) + '%').join(' → ')
})
</script>

<template>
  <p v-if="!evidence" class="note">本条记录缺少形态数据，无法判断是否满足。</p>
  <div v-else class="patterns">
    <p class="note">这些因子用于核对观察条件，不单独生成买单，也不改变当前排名。</p>
    <article v-for="(item, key) in communityPatterns" :key="key">
      <div class="title-line">
        <h3>{{ item.name }}</h3>
        <strong v-if="evidence.matched.includes(key)"><Check :size="15"/>满足</strong>
        <strong v-else class="miss"><Minus :size="15"/>未满足</strong>
        <a :href="item.url" target="_blank" rel="noopener noreferrer" :aria-label="item.name+'参考原文'">
          参考原文<ArrowUpRight :size="14"/>
        </a>
      </div>
      <template v-if="key==='nr7'">
        <p>NR7 要求当日高低价差大于零，且严格小于此前六天中最小的价差。</p>
        <dl>
          <div><dt>当日价差</dt><dd>{{ evidence.width.toFixed(2) }} 元</dd></div>
          <div><dt>前六日最小价差</dt><dd>{{ evidence.previous_min.toFixed(2) }} 元</dd></div>
        </dl>
      </template>
      <template v-else-if="key==='contraction'">
        <p>近 15 个交易日每 5 日一段，波幅为段内高低价差除以最高价。三段波幅须依次减小且末段大于零，两项成交量比均须小于 1。</p>
        <dl>
          <div class="spans"><dt>三段波幅（由早到晚）</dt><dd>{{ ranges }}</dd></div>
          <div><dt>近五日总量 / 前五日总量</dt><dd>{{ volume(evidence.dry) }} 倍</dd></div>
          <div><dt>当日量 / 前五日均量</dt><dd>{{ volume(row.multiple) }} 倍</dd></div>
        </dl>
      </template>
      <template v-else>
        <p>昨收高于十日均线。当日均线上行，最低价触线或跌破，收盘不低于均线，当日量低于前五日均量。</p>
        <dl>
          <div><dt>昨收</dt><dd>{{ evidence.prior_close.toFixed(2) }} 元</dd></div>
          <div><dt>昨日十日均线</dt><dd>{{ evidence.prior_ma10.toFixed(3) }} 元</dd></div>
          <div><dt>当日十日均线</dt><dd>{{ evidence.ma10.toFixed(3) }} 元</dd></div>
          <div><dt>当日最低</dt><dd>{{ evidence.low.toFixed(2) }} 元</dd></div>
          <div><dt>当日收盘</dt><dd>{{ row.price.toFixed(2) }} 元</dd></div>
          <div><dt>当日量 / 前五日均量</dt><dd>{{ volume(row.multiple) }} 倍</dd></div>
        </dl>
      </template>
    </article>
  </div>
</template>

<style scoped>
.patterns { color:var(--nav); font-size:13px; line-height:1.65 }
.note { color:var(--muted); font-size:13px; margin:8px 0 0 }
article { margin-top:10px; padding-top:9px; border-top:1px solid var(--grid) }
.title-line, strong, a { display:flex; align-items:center; gap:4px }
.title-line { flex-wrap:wrap; gap:4px 12px }
h3 { font-size:15px; color:var(--ink); margin:0 }
strong { color:var(--accent); font-weight:500 }
.miss { color:var(--muted) }
a { margin-left:auto }
article p { margin:4px 0 6px }
dl { display:flex; flex-wrap:wrap; gap:4px 16px; margin:0 }
dl > div { flex:1 1 135px; min-width:0 }
dt { font-size:12px; color:var(--muted) }
dd { margin:0; color:var(--ink); font-variant-numeric:tabular-nums; font-size:14px; font-weight:600 }
.spans { flex-basis:100% }
@media(max-width:520px) {
  dl > div { flex-basis:42% }
  .title-line { gap:4px 8px }
}
</style>
