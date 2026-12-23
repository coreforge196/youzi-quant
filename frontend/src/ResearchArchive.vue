<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
/** 原研究的前三级候选独立查询，不与每天实际保存的公开版混排。 */
import { computed, onMounted, ref, watch } from 'vue'
import { api, percent, tone } from '@/market'
import Pagination from '@/Pagination.vue'
import SortLabel from '@/SortLabel.vue'
import { useSorting } from '@/sorting'
import { usePagination } from '@/pagination'
import MarketChart from '@/MarketChart.vue'

interface Signal {
  date: string
  code: string
  rank: number
  price: number
  r: number
  r5: number
  sector: string
  moves: (number | null)[]
}

interface Archive {
  total: number
  days: number
  first: string
  last: string
  rows: Signal[]
  full: boolean
  downloaded: number
}

const data = ref<Archive>()
const year = ref('')
const code = ref('')
const error = ref('')
const active = ref<Signal>()
const years = computed(() => {
  if (!data.value?.total) return []
  const end = Number(data.value.last.slice(0,4))
  const start = Number(data.value.first.slice(0,4))
  return Array.from({ length:end-start+1 }, (_,i) => end-i)
})
const { sorted, order, sort } = useSorting(() => data.value?.rows ?? [], {
  信号日: r => r.date, 排名: r => r.rank, 代码: r => r.code, 当时行业: r => r.sector, 收盘: r => r.price,
  当日: r => r.r, '5 日涨幅': r => r.r5, 次日: r => r.moves[0], '3 日后': r => r.moves[1], '5 日后': r => r.moves[2]
})
const { rows, pager } = usePagination(() => sorted.value, [order, data])
watch([order, () => pager.page, () => pager.size], () => { active.value = undefined })
let seq = 0

async function load() {
  const current = ++seq
  const params = new URLSearchParams()
  if (year.value) params.set('year', year.value)
  if (code.value) params.set('code', code.value)
  try {
    const info = await api<Archive>('archive?' + params)
    if (current !== seq) return
    data.value = info
    if (info.total && !year.value) year.value = info.last.slice(0,4)
    active.value = undefined
    error.value = ''
  } catch {
    if (current === seq) error.value = '研究库读取失败，请检查数据文件'
  }
}

onMounted(load)
</script>

<template>
  <section class="panel">
    <h2>强势回调 · 原研究信号</h2>
    <p v-if="error">{{ error }}</p>
    <p v-else-if="!data">正在读取冻结研究库…</p>
    <p v-else-if="!data.total">未安装研究数据。请按 README 放入已授权的冻结输入。</p>
    <template v-else>
      <p>{{ data.first }} 至 {{ data.last }}，共 {{ data.days.toLocaleString() }} 个信号日、{{ data.total.toLocaleString() }} 条记录。原研究每日最多三只，与个人选股记录分开统计。</p>
      <p>后续涨跌按市场交易日复合计算，停牌、缺失或未到期显示 —。仅供观察，不代表成交收益。</p>
      <form class="archive-tools" @submit.prevent="load">
        <SelectField>
          <select v-model="year" aria-label="研究年份" @change="load">
            <option v-for="y in years" :key="y" :value="String(y)">{{ y }} 年</option>
          </select>
        </SelectField>
        <input v-model.trim="code" aria-label="股票代码" placeholder="六位股票代码" pattern="[0-9]{6}" maxlength="6">
        <button>查询</button>
        <button type="button" @click="code='';load()">重置</button>
      </form>
      <p v-if="!data.full">已载入信号及后续行情切片。完整日线库尚未就绪<span v-if="data.downloaded">，已下载 {{ (data.downloaded/1e6).toFixed(1) }} MB</span>。</p>
      <div v-if="active && data.full">
        <h2>{{ active.code }} · 截至 {{ active.date }} <button @click="active=undefined">收起图表</button></h2>
        <MarketChart batch="archive" :day="active.date" :code="active.code" />
      </div>
      <div class="table-wrap"><table>
        <thead><tr><th v-for="label in sort.labels" :key="label"><SortLabel :sort="sort" :label="label"/></th></tr></thead>
        <tbody><tr v-for="row in rows" :key="row.date+row.code">
          <td>{{ row.date }}</td><td>{{ row.rank }}</td>
          <td><button v-if="data.full" @click="active=row">{{ row.code }}</button><span v-else>{{ row.code }}</span></td>
          <td>{{ row.sector || '—' }}</td><td>{{ row.price.toFixed(2) }}</td>
          <td :class="tone(row.r)">{{ percent(row.r) }}</td><td :class="tone(row.r5)">{{ percent(row.r5) }}</td>
          <td v-for="(v,j) in row.moves" :key="j" :class="tone(v)">{{ percent(v) }}</td>
        </tr></tbody>
      </table></div>
      <Pagination :pager="pager" label="历史信号"/>
    </template>
  </section>
</template>

<style scoped>
.archive-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin: 8px 0 16px }
.archive-tools > :is(button, input, select), h2 button {
  border: 1px solid var(--border);
  border-radius: 5px;
  padding: 6px 12px;
  color: var(--accent);
  font-size: 14px;
  flex: none;
  background: var(--panel);
}
.archive-tools input { width: 140px; color: inherit }
</style>
