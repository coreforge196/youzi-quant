<script setup lang="ts">
/** 强中择优是独立观察页，只读取当季模型与核验日线，不冻结首名或提交模拟委托。 */
import { computed, onMounted, ref, watch } from 'vue'
import { ChartNoAxesColumn, ListFilter, RefreshCw, SlidersHorizontal } from 'lucide-vue-next'
import DataList from '@/DataList.vue'
import FactorAttribution from '@/FactorAttribution.vue'
import PanelDialog from '@/PanelDialog.vue'
import PatternReview from '@/PatternReview.vue'
import { loadStrength, type RankedStock, type StrengthPreview } from '@/flow'
import { percent, tone, type Status } from '@/market'

const props = defineProps<{ status:Status }>()
const report = ref<StrengthPreview>()
const inspected = ref<RankedStock>()
const review = ref<'strength' | 'goals'>()
const loading = ref(false)
const error = ref('')
const leader = computed(() => report.value?.items[0])
const weak = computed(() => (report.value?.breadth ?? 0) <= .5)
const caption = computed(() => {
  if (!leader.value) return '暂无可评分的强势股'
  if (weak.value) return '大盘条件未通过，仅供观察'
  return report.value?.items.length === 1 ? '仅一只符合条件' : '研究排名第一'
})
const fields = {
  模型排名:(r:RankedStock) => r.rank,
  股票:(r:RankedStock) => r.code,
  收盘价:(r:RankedStock) => r.price,
  涨跌幅:(r:RankedStock) => r.change,
  择优分:(r:RankedStock) => r.score,
  原量价排名:(r:RankedStock) => r.flow_rank,
  同行排名:(r:RankedStock) => r.industry_rank / r.industry_size,
  放量强势日:(r:RankedStock) => r.burst_days,
}

function quote(row:RankedStock) {
  return '#quotes?code='+row.code+'&day='+report.value?.day
}
let revision = 0
async function refresh() {
  const request = ++revision
  loading.value = true
  error.value = ''
  inspected.value = undefined
  report.value = undefined
  try {
    const data = await loadStrength()
    if (request !== revision) return
    if (!data.ready) {
      error.value = data.reason || '缺少核验日线或模型包'
      return
    }
    if (!data.day || data.fields !== 38 || data.breadth == null || !Array.isArray(data.items)
      || data.items.some((r,i) => r.rank !== i+1 || !Number.isFinite(r.score)
        || r.attribution?.factors?.length !== data.fields)) throw new Error('评分不完整')
    report.value = data
  } catch {
    if (request === revision) error.value = '强中择优评分读取失败，请检查后端版本和本机模型包。'
  } finally {
    if (request === revision) loading.value = false
  }
}
onMounted(refresh)
watch(() => props.status.market_cutoff, refresh)
watch(() => props.status.jobs.some(j => ['increment','daily'].includes(j.kind) && j.state==='running'),
  (busy,previous) => { if (!busy && previous) void refresh() })
</script>

<template>
  <section class="preview" aria-label="强中择优观察" :aria-busy="loading">
    <div class="bar">
      <h2><ChartNoAxesColumn :size="18"/>强中择优</h2>
      <time v-if="report?.day">{{ report.day }} 收盘</time>
      <div class="tools">
        <button aria-haspopup="dialog" @click="review='goals'">收益目标</button>
        <button aria-haspopup="dialog" @click="review='strength'"><ChartNoAxesColumn :size="15"/>强势回测</button>
        <button :disabled="loading" @click="refresh"><RefreshCw :size="15"/>刷新</button>
      </div>
    </div>
    <p v-if="loading" role="status" class="empty">正在核对当季模型和收盘数据…</p>
    <p v-else-if="error" role="alert" class="empty">{{ error }} <a href="#quotes?tab=data">检查日线</a></p>
    <template v-else-if="report">
      <div class="overview">
        <div class="headline">
          <div class="mode">{{ caption }}</div>
          <a v-if="leader" class="stock" :href="quote(leader)">{{ leader.name }} <small>{{ leader.code }}</small></a>
          <p v-if="weak">主板上涨占比 {{ ((report.breadth ?? 0)*100).toFixed(2) }}%，本轮检查行业补位条件。</p>
          <p v-else-if="!leader">{{ report.reason || '没有同时通过强势、行业、趋势和净增长条件的股票。' }}</p>
          <p v-if="report.items.length===1">仅一只通过个股条件，缺少同组对手，无法比较优劣。</p>
          <p v-if="leader && report.items.length>1">按择优分从高到低排列，同分沿用量价模型的比较规则。</p>
        </div>
        <dl>
          <div><dt>强势蓄势</dt><dd>{{ report.strong }} 只</dd></div>
          <div><dt>{{ weak ? '试算' : '参与排名' }}</dt><dd>{{ report.items.length }} 只</dd></div>
          <div><dt>训练样本</dt><dd>{{ report.samples.toLocaleString('zh-CN') }} 条</dd></div>
          <div><dt>模型因子</dt><dd>{{ report.fields }} 项</dd></div>
        </dl>
      </div>
      <div class="meta">
        <span>{{ report.quarter }} · 训练截至 {{ report.trained_through }}</span>
        <span>此处只展示强势排名。模拟买入以逆势补位的正式首名为准。</span>
        <a href="#screener"><ListFilter :size="14"/>查看全部筛选条件</a>
      </div>
    </template>
  </section>
  <section v-if="report && leader" class="ranking">
    <div class="bar">
      <h2>{{ weak ? '观察名单' : '模型排名' }}</h2>
      <span>择优分只比较当日股票，负分不代表预测下跌。</span>
    </div>
    <DataList :fields="fields" :items="report.items" :identify="r=>r.code" label="强中择优" mobile-sort>
      <template #模型排名="{row}">{{ report.items.length===1 ? '—' : row.rank }}</template>
      <template #股票="{row}"><a :href="quote(row)" class="symbol">{{ row.name }}<small>{{ row.code }}</small></a></template>
      <template #收盘价="{row}">{{ row.price.toFixed(2) }}</template>
      <template #涨跌幅="{row}"><span :class="tone(row.change)">{{ percent(row.change*100) }}</span></template>
      <template #择优分="{row}"><b>{{ row.score.toFixed(5) }}</b></template>
      <template #同行排名="{row}">{{ row.industry_rank }} / {{ row.industry_size }}</template>
      <template #放量强势日="{row}">{{ row.burst_days }} 天</template>
      <template #actions="{row}">
        <button aria-haspopup="dialog" @click="inspected=row"><SlidersHorizontal :size="14"/>看因子</button>
      </template>
    </DataList>
  </section>
  <PanelDialog v-if="inspected" :title="inspected.name+' · 强中择优'" :width="680" @close="inspected=undefined">
    <FactorAttribution :row="inspected" :day="report?.day ?? undefined" score-name="择优分"/>
  </PanelDialog>
  <PatternReview v-if="review" :open-strength="review==='strength'" :open-goals="review==='goals'" @close="review=undefined"/>
</template>

<style scoped>
.preview,.ranking { font-size:14px; color:var(--nav); font-variant-numeric:tabular-nums }
.bar,.meta,.tools,.meta a,button { display:flex; align-items:center; flex-wrap:wrap; gap:6px 12px }
.bar,.meta { padding:15px 22px; color:var(--muted); font-size:13px }
.bar { border-bottom:1px solid var(--grid) }
.bar h2,.stock,.symbol,dd { color:var(--ink) }
.bar h2 svg,.mode,b { color:var(--accent) }
.tools,.meta a { margin-left:auto }
button { padding:7px 11px; gap:6px; border:1px solid var(--border); border-radius:7px; color:var(--nav); font-size:13px }
button:hover { color:var(--accent); border-color:var(--accent) }
.overview { display:grid; grid-template-columns:1fr minmax(300px,42%); gap:18px; padding:24px; align-items:center }
.mode { font-weight:600; margin-bottom:8px }
.stock { display:inline-block; font-size:26px; font-weight:650; margin-bottom:5px }
.stock small,.symbol small { color:var(--muted); font-weight:400; font-size:13px }
p { line-height:1.8 }
dl { background:var(--tint); padding:15px 22px; border-radius:8px; display:grid; grid-template-columns:1fr 1fr; gap:14px }
dt { color:var(--muted); font-size:13px }
dd { margin:3px 0 0; font-size:18px; font-weight:600 }
.meta { border-top:1px solid var(--grid) }
.meta a { gap:5px }
.ranking { margin-top:16px }
.ranking :deep(td),.ranking :deep(th) { padding-inline:12px }
.symbol { display:grid; text-align:left; font-weight:600 }
@media(max-width:840px) {
  .overview { grid-template-columns:1fr; padding:16px; font-size:13px }
  .bar,.meta { padding:12px 16px }
  .tools { margin:0; gap:6px }
  .meta a { margin-left:0 }
  .stock { font-size:22px }
}
@media(max-width:600px) {
  .ranking :deep(.mobile-sort) { padding-top:10px }
  .ranking :deep(thead) { display:none }
  .ranking :deep(tr) { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px 4px; padding:14px; border-top:1px solid var(--grid) }
  .ranking :deep(td) { padding:0; text-align:left; border:none; white-space:normal; overflow-wrap:anywhere }
  .ranking :deep([data-field=股票]) { grid-column:1; grid-row:1 }
  .ranking :deep([data-field=择优分]) { grid-column:2; grid-row:1 }
  .ranking :deep(td:last-child) { grid-column:3; grid-row:1; justify-self:end }
  .ranking :deep(td:last-child button) { font-size:12px; padding:6px }
  .ranking :deep(td[data-field]:not([data-field=股票]))::before {
    content:attr(data-field); display:block; color:var(--muted); font-size:12px
  }
}
</style>
