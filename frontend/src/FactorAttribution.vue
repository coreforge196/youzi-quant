<script setup lang="ts">
/** 只解释量价模型在该信号日的排序分，筛选结果和排名沿用原始记录。 */
import { computed } from 'vue'
import TechnicalReadings from '@/TechnicalReadings.vue'
import { useOutlook } from '@/useOutlook'
import DataList from '@/DataList.vue'
import type { FlowCandidate } from '@/flow'

const props = defineProps<{
  /** 选股明细中的原始候选，未通过筛选时仍可能有评分。 */
  row: Pick<FlowCandidate, 'code' | 'score' | 'attribution'> & Partial<Pick<FlowCandidate, 'state' | 'reason'>>
  /** 传入模型的实际分数名称，避免混淆两个排名。 */
  scoreName?: string
  /** 参考指标只使用信号日及以前的数据。 */
  day?: string
}>()
type Factor = NonNullable<FlowCandidate['attribution']>['factors'][number]

const {report,error} = useOutlook({
  get code() { return props.row.code },
  get day() { return props.day ?? '' }
})
const reference = computed<Record<string,number|undefined>>(() => {
  const t = report.value?.technical
  const close = report.value?.close
  return {
    'KDJ · K':t?.k, 'KDJ · D':t?.d, 'KDJ · J':t?.j,
    'MACD 柱 / 收盘价':close && t?.macd != null ? 100*t.macd/close : undefined,
    'MACD 柱变化 / 收盘价':close && t?.macd_delta != null ? 100*t.macd_delta/close : undefined
  }
})
const factors = computed(() => {
  const details = props.row.attribution
  if (!details?.factors.length || !Number.isFinite(details.base)) return []
  return [...details.factors].sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution))
})
// 所有分页共用同一刻度，切换排序后条形长度保持可比。
const largest = computed(() => Math.abs(factors.value[0]?.contribution ?? 0) || 1)
const fields = {
  因子: (item: Factor) => item.name,
  当日值: (item: Factor) => item.value,
  贡献分: (item: Factor) => item.contribution
}
const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 3 })
function reading(item: Factor) {
  if (item.value == null) {
    const value = reference.value[item.name]
    if (typeof value === 'number') return number.format(value) + item.unit + '（参考）'
    return item.name in reference.value ? '模型无输入' : '缺失'
  }
  const unit = item.unit && item.unit !== '%' ? ' ' + item.unit : item.unit
  const small = item.value !== 0 && Math.abs(item.value) < .001
  return (small ? item.value.toPrecision(2) : number.format(item.value)) + unit
}

function points(value: number, signed = false) {
  // 保留很小的贡献方向，避免把非零显示为零。
  const small = value !== 0 && Math.abs(value) < .00001
  return (signed && value > 0 ? '+' : '') + (small ? value.toPrecision(2) : value.toFixed(5))
}
</script>

<template>
  <div class="attribution">
    <section v-if="day" class="reference" aria-label="收盘指标参考">
      <TechnicalReadings v-if="report?.technical" :values="report.technical"/>
      <p v-else>{{ error || report ? '当日参考指标不可用' : '正在读取收盘指标…' }}</p>
      <p v-if="report?.technical">行情指标按参考昨收衔接。评分模型遇到除权价差等情况会重新累计，未满 60 根时 KDJ 和 MACD 按缺省值评分。RSI 和标注「参考」的值不参与评分。</p>
    </section>
    <p v-if="row.score == null" class="reason">
      <template v-if="row.state === 'filtered'">未参与量价评分。{{ row.reason }}</template>
      <template v-else>本条记录缺少量价分，暂时无法解释评分。</template>
    </p>
    <template v-else>
      <dl>
        <div><dt>{{ scoreName || '量价分' }}</dt><dd>{{ points(row.score) }}</dd></div>
        <template v-if="row.attribution && factors.length">
          <div><dt>模型基准分</dt><dd>{{ points(row.attribution.base) }}</dd></div>
          <div><dt>合计加减分</dt><dd>{{ points(row.score - row.attribution.base, true) }}</dd></div>
        </template>
      </dl>
      <p v-if="row.state === 'filtered'" class="reason">已评分，未通过筛选。{{ row.reason }}。</p>
      <p>{{ scoreName || '量价分' }}仅用于同日排名，不能当作收益率、胜率或买卖门槛。</p>
      <p v-if="!factors.length">本条记录缺少因子贡献，暂时无法解释评分。</p>
      <template v-else>
        <p>基准分加上各项 SHAP 贡献得到{{ scoreName || '量价分' }}。右侧蓝条加分，左侧橙条减分。</p>
        <DataList :key="row.code" label="评分因子" :items="factors" :fields="fields" :identify="item => item.name">
          <template #当日值="{ row: item }">{{ reading(item) }}</template>
          <template #贡献分="{ row: item }">
            <div class="effect" :class="{ raise: item.contribution > 0, lower: item.contribution < 0 }">
              <span class="scale">
                <svg viewBox="0 0 100 14" aria-hidden="true">
                  <path d="M50 0v14" stroke="var(--muted)"/>
                  <rect :x="50 + 50 * Math.min(item.contribution, 0) / largest"
                    :width="50 * Math.abs(item.contribution) / largest" y="3" height="8" rx="2" fill="currentColor"/>
                </svg>
                <span v-if="item.contribution">{{ item.contribution > 0 ? '加分' : '减分' }}</span>
              </span>
              <b>{{ points(item.contribution, true) }}</b>
            </div>
          </template>
        </DataList>
      </template>
    </template>
  </div>
</template>

<style scoped>
.reference { margin-bottom:14px }
.reference p { color:var(--muted); font-size:12px; margin-top:8px }
.attribution { margin-top:12px; font-size:13px; line-height:1.6 }
dl { display:flex; gap:10px; padding:12px 14px; margin:0 0 10px; background:var(--tint); border-radius:8px }
dl > div { flex:1; min-width:0 }
dt { color:var(--muted); font-size:12px }
dd { margin:1px 0 0; font-size:16px; font-weight:600; color:var(--ink); overflow-wrap:anywhere }
dl > div:first-child dd,.raise { color:var(--accent) }
.reason,.lower { color:var(--amber) }
p { margin:4px 0 }
.attribution :deep(table) { table-layout:fixed; margin-top:12px }
.attribution :deep(th), .attribution :deep(td) { padding:7px 8px; white-space:normal; overflow-wrap:anywhere }
.attribution :deep(:is(th,td):nth-child(2)) { text-align:right; width:25% }
.attribution :deep(:is(th,td):last-child) { width:40% }
.effect { display:flex; gap:6px; align-items:center; justify-content:flex-end }
.effect b { min-width:9ch; font-weight:600 }
.scale { flex:1; display:grid; grid-template-columns:1fr 1fr; align-items:center; justify-items:center }
.scale svg { grid-area:1/1/2/3; width:100%; height:14px }
.scale span { grid-area:1/1; opacity:0; font-size:12px }
.lower .scale span { grid-column:2 }
.attribution :deep(tr:hover) .scale span { opacity:1 }
@media(max-width:520px) {
  dl { padding:9px 8px; gap:5px }
  dd { font-size:14px }
  .attribution :deep(th), .attribution :deep(td) { padding:6px 4px; font-size:12px }
  .attribution :deep(:is(th,td):nth-child(2)) { width:30% }
  .attribution :deep(:is(th,td):last-child) { width:31% }
  .effect { display:grid; gap:0 }
  .scale svg { height:10px }
  .scale span { display:none }
}
</style>
