<script setup lang="ts">
/** 统一展示相似条件、估计缺失原因和已到期偏差。 */
import { percent, tone } from '@/market'
import type { Outlook } from '@/useOutlook'
import type { LiveCandle } from '@/useLiveCandle'
defineProps<{report:Outlook, snapshot?:LiveCandle}>()
</script>

<template>
  <div class="similarity">
    <p>{{ report.day }} 收盘 {{ report.close.toFixed(2) }} 元<template v-if="report.trend">，近五日 {{ percent(report.trend.r5) }}</template>。<template v-if="snapshot && snapshot.prior===report.day">{{ snapshot.bar[0] }} {{ snapshot.time }} 临时 {{ percent(snapshot.change) }}，未计入收盘统计。</template></p>
    <p v-if="report.insufficient?.length" class="sparse">
      <span v-for="r in report.insufficient" :key="r.days">后 {{ r.days }} 日仅 {{ r.samples }} 个相似样本（间隔取样 {{ r.spaced }} 个）。</span>
      间隔取样不足 20 个，暂不判断对应期限涨跌。
    </p>
    <div v-if="report.horizons.length" class="table-wrap">
      <table aria-label="未来走势估计">
        <thead><tr><th>交易日</th><th>相似 / 有效</th><th>历史上涨占比</th><th>历史中位</th><th>中间 50% 区间</th><th>对照中位</th></tr></thead>
        <tbody>
          <tr v-for="row in report.horizons" :key="row.days">
            <td>后 {{ row.days }} 日{{ row.days===5?'（参考）':'' }}</td><td>{{ row.samples??report.samples }} / {{ row.control??report.control }}</td>
            <td>{{ row.up.toFixed(1) }}%</td><td :class="tone(row.median)">{{ percent(row.median) }}</td>
            <td>{{ percent(row.low) }} ～ {{ percent(row.high) }}</td><td>{{ percent(row.baseline) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!report.insufficient?.length">相似样本不足，暂不估计涨跌。</p>
    <p>从 {{ report.first }} 起逐日匹配同股当日涨跌方向、五日方向和均线位置，五日涨幅相差不超过 5 个百分点。每隔至少 5 个交易日取样检查数量。样本可重叠，历史占比不代表未来上涨概率。</p>
    <template v-if="report.reviews?.length">
      <h4>截至 {{ report.day }} 已到期的走势复核</h4>
      <div class="table-wrap">
        <table aria-label="已到期走势复核">
          <thead><tr><th>起算日</th><th>起算收盘</th><th>期限</th><th>当时历史中位</th><th>实际涨跌</th><th>偏差（百分点）</th></tr></thead>
          <tbody>
            <tr v-for="r in report.reviews" :key="r.days">
              <td>{{ r.start }}</td><td>{{ r.close.toFixed(2) }}</td><td>{{ r.days }} 日</td>
              <td>{{ r.median==null?'样本不足':percent(r.median) }}</td>
              <td :class="tone(r.actual)">{{ percent(r.actual) }}</td>
              <td>{{ r.error==null?'—':r.error.toFixed(2) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p>按起算日当时可见数据重算。偏差为实际涨跌减历史中位，均未扣费用。缺价、停牌或昨收不连续的区间不展示。</p>
    </template>
  </div>
</template>

<style scoped>
.similarity { color:var(--muted); font-size:13px; line-height:1.7; min-width:0 }
p { margin:8px 0 }
h4 { font-size:14px; margin:15px 0 8px; color:var(--ink) }
.sparse { color:var(--amber); background:var(--warm); padding:10px 12px; border-radius:6px }
.sparse span { display:inline-block }
table { width:100%; white-space:nowrap; font-variant-numeric:tabular-nums }
th,td { padding:9px 10px; font-size:13px }
</style>
