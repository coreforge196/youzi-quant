<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
/** 任务按启动顺序倒排。短日志复用状态轮询，超出摘要范围时向服务端分页查询。 */
import { computed, ref, watch } from 'vue'
import { api, jobNames, type Selection, type Status } from '@/market'
import { usePager, usePagination } from '@/pagination'
import Pagination from '@/Pagination.vue'
import SortMenu from '@/SortMenu.vue'
import SortLabel from '@/SortLabel.vue'
import { useSorting } from '@/sorting'

const props = defineProps<{ status: Status, record?: Selection, fixedKind?:string, account?:number }>()
const states = { running: '运行中', success: '已完成', failed: '失败' }
const kind = ref(props.fixedKind ?? '')
const origin = {manual:'手动', scheduled:'定时', linked:'联动', config:'设置变更'}
const state = ref('')
const remote = computed(() => !!props.status.has_more_jobs)
const local = computed(() => props.status.jobs.filter(job =>
  (!kind.value || job.kind === kind.value) && (props.account == null || props.account === job.account) && (!state.value || job.state === state.value)))
const { sorted, sort, order } = useSorting(() => local.value, {
  开始时间: j => j.started, 任务名称: j => jobNames[j.kind], 状态: j => states[j.state]
})
const history = ref<{ total: number, rows: Status['jobs'] }>({ total: 0, rows: [] })
const pager = usePager(() => remote.value ? history.value.total : local.value.length, [kind, state, order])
const failed = ref(false)
const loading = ref(false)
const retry = ref(0)
const rows = computed(() => {
  if (!remote.value) return sorted.value.slice(pager.start, pager.start + pager.size)
  // 运行中的任务只更新描述，不在每次轮询时重新加载分页。
  const latest = props.status.jobs[0]
  return history.value.rows.map(job => job.id === latest?.id ? latest : job)
})
watch([remote, kind, state, order, () => pager.page, () => pager.size, retry,
  () => props.status.jobs[0]?.id, () => props.status.jobs[0]?.state],
async (_, __, cleanup) => {
  failed.value = false
  loading.value = remote.value
  if (!remote.value) return
  let stale = false
  cleanup(() => { stale = true })
  const params = new URLSearchParams({ page: String(pager.page), size: String(pager.size) })
  if (sort.key) {
    params.set('sort', ['started', 'kind', 'state'][sort.labels.indexOf(sort.key)])
    params.set('direction', sort.descending ? 'desc' : 'asc')
  }
  if (kind.value) params.set('kind', kind.value)
  if (props.account != null) params.set('account', String(props.account))
  if (state.value) params.set('state', state.value)
  try {
    const response = await api<typeof history.value>('jobs?' + params)
    if (!stale) history.value = response
  } catch {
    if (!stale) failed.value = true
  } finally {
    if (!stale) loading.value = false
  }
}, { immediate: true })

const { sorted: missingList, sort: missingSort, order: missingOrder } = useSorting(() => props.record?.missing ?? [], {
  代码: r => r[0], 名称: r => r[1], 原因: r => r[2]
})
const { rows: missing, pager: missingPager } = usePagination(() => missingList.value, [missingOrder, () => props.record?.id])
const issues = computed(() => Object.entries(props.status.latest?.issues ?? {}))

function describe(job: Status['jobs'][number]) {
  if (job.state !== 'running') return job.message
  return job.message.replace(/^沪深日线采集 · (\d{4}-\d{2}-\d{2}) 未复权日线$/, '正在采集 $1 的未复权日线')
}
</script>

<template>
  <section>
    <div class="list-filters">
      <SelectField v-if="!fixedKind">
        <select v-model="kind" aria-label="任务名称">
          <option value="">全部任务</option>
          <option v-for="(name,key) in jobNames" :key="key" :value="key">{{ name }}</option>
        </select>
      </SelectField>
      <SelectField>
        <select v-model="state" aria-label="任务状态">
          <option value="">全部状态</option>
          <option v-for="(name,key) in states" :key="key" :value="key">{{ name }}</option>
        </select>
      </SelectField>
      <SortMenu :sort="sort"/>
      <button v-if="(kind && !fixedKind) || state" @click="kind=fixedKind ?? ''; state=''">重置</button>
    </div>
    <div class="table-wrap">
      <table class="logs" aria-label="运行日志">
        <thead><tr><th v-for="label in sort.labels" :key="label"><SortLabel :sort="sort" :label="label"/></th><th>进度与结果</th></tr></thead>
        <tbody>
          <tr v-if="loading"><td class="empty" colspan="4">正在读取日志…</td></tr>
          <tr v-else-if="failed"><td class="empty" colspan="4">日志读取失败 <button @click="retry++">重试</button></td></tr>
          <tr v-else-if="!rows.length"><td class="empty" colspan="4">{{ kind || state ? '没有符合条件的任务' : '暂无运行日志' }}</td></tr>
          <template v-else>
            <tr v-for="job in rows" :key="job.id">
              <td><time>{{ job.started }}</time><small v-if="job.finished">结束 {{ job.finished.slice(0,10)===job.started.slice(0,10) ? job.finished.slice(11) : job.finished }}</small></td>
              <td><strong>{{ jobNames[job.kind] || job.kind }}</strong>
                <small>{{ job.origin ? origin[job.origin] : job.kind==='daily' ? '定时' : '来源未记录' }}{{ job.account ? ' · 账户 '+job.account : '' }}</small>
              </td>
              <td><span class="state" :class="job.state">{{ states[job.state] }}</span></td>
              <td class="message">{{ describe(job) }}</td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
    <Pagination v-if="!failed" :pager="pager" label="运行日志"/>
  </section>
  <details v-if="!fixedKind">
    <summary>自动选股与行情核验</summary>
    <section class="panel">
      <p v-if="status.schedule">自动选股{{ status.schedule.enabled ? '已开启，每日 ' + status.schedule.run_time + ' 检查，失败后每 ' + status.schedule.retry_minutes + ' 分钟重试' : '已关闭' }}。上次检查 {{ status.last_check || '暂无记录' }}</p>
      <p>东方财富涨停池、搜狐未复权日线、腾讯交易日与简称核对。北京时间 18:00 后纳入当天收盘。</p>
      <p v-if="status.latest">{{ status.latest.date }} 核验通过 {{ status.latest.valid }} / {{ status.latest.total }} 只
        <span v-for="[reason,count] in issues" :key="reason"> · {{ reason }} {{ count }} 只</span>
      </p>
      <template v-if="missingPager.total">
        <h2>{{ record?.date }} 归档待核验明细</h2>
        <div class="table-wrap"><table>
          <thead><tr><th v-for="label in missingSort.labels" :key="label"><SortLabel :sort="missingSort" :label="label"/></th></tr></thead>
          <tbody><tr v-for="[code,name,reason] in missing" :key="code">
            <td>{{ code }}</td><td>{{ name }}</td><td>{{ reason }}</td>
          </tr></tbody>
        </table></div>
        <Pagination :pager="missingPager" label="待核验明细"/>
      </template>
    </section>
  </details>
</template>

<style scoped>
.list-filters button { color:var(--accent); padding:6px }
.logs :is(th,td) { text-align:left; padding:14px 18px }
.logs th:nth-child(1) { width:195px }
.logs th:nth-child(2) { width:160px }
.logs th:nth-child(3) { width:110px }
.logs small { display:block; margin-top:4px; color:var(--muted); font-size:12px }
.logs time { color:var(--muted); font-size:13px }
.logs .empty { text-align:center; padding:40px }
.logs .message { white-space:pre-wrap; overflow-wrap:anywhere; line-height:1.65 }
.state { display:inline-flex; align-items:center; gap:6px; font-size:13px; font-weight:600 }
.state::before { content:''; width:7px; height:7px; background:currentColor; border-radius:50% }
.success { color:var(--accent) }
.running { color:var(--amber) }
.failed { color:var(--red) }
details { margin-top:16px }
details summary { background:var(--panel); border:1px solid var(--border); padding:14px 18px }
@media(max-width:760px) {
  .logs, .logs tbody { display:block }
  .logs thead { display:none }
  .logs tr { display:grid; grid-template-columns:1fr auto; gap:6px; padding:14px 16px; border-top:1px solid var(--border) }
  .logs td { padding:0; border:none }
  .logs td:first-child,.logs .message { grid-column:1/-1; font-size:13px }
}
</style>
