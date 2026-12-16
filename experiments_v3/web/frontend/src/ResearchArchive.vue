<script setup lang="ts">
/** 原研究的前三级候选独立查询，不与每天实际保存的公开版混排。 */
import { computed, onMounted, ref } from 'vue'
import { api, percent, tone } from '@/market'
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
const page = ref(1)
const active = ref<Signal>()
const size = 30
const years = computed(() => {
  if (!data.value?.total) return []
  const end = Number(data.value.last.slice(0,4))
  const start = Number(data.value.first.slice(0,4))
  return Array.from({ length:end-start+1 }, (_,i) => end-i)
})
const rows = computed(() => data.value?.rows.slice((page.value-1)*size,page.value*size) ?? [])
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
    page.value = 1
    error.value = ''
  } catch {
    if (current === seq) error.value = '研究库读取失败，请检查数据文件'
  }
}

onMounted(load)
</script>

<template>
  <section class="panel">
    <h2>历史复算 · R 强势回调</h2>
    <p v-if="error">{{ error }}</p>
    <p v-else-if="!data">正在读取冻结研究库…</p>
    <p v-else-if="!data.total">未安装研究数据。请按 README 放入已授权的冻结输入。</p>
    <template v-else>
      <p>{{ data.first }} 至 {{ data.last }}，共 {{ data.days.toLocaleString() }} 个信号日、{{ data.total.toLocaleString() }} 条记录。原研究每日最多三只，与公开版每日归档分开统计。</p>
      <p>后续涨跌按市场交易日复合计算，停牌、缺失或未到期显示 —。仅供观察，不代表成交收益。</p>
      <form class="archive-tools" @submit.prevent="load">
        <select v-model="year" aria-label="研究年份" @change="load">
          <option v-for="y in years" :key="y" :value="String(y)">{{ y }} 年</option>
        </select>
        <input v-model.trim="code" aria-label="股票代码" placeholder="六位股票代码" pattern="[0-9]{6}" maxlength="6">
        <button>查询</button>
        <button type="button" @click="code='';load()">重置</button>
        <span>共 {{ data.rows.length }} 条</span>
        <button type="button" :disabled="page<=1" @click="page--">上一页</button>
        <span>{{ page }} / {{ Math.max(1,Math.ceil(data.rows.length/size)) }}</span>
        <button type="button" :disabled="page*size>=data.rows.length" @click="page++">下一页</button>
      </form>
      <p v-if="!data.full">已载入信号及后续行情切片。完整日线库尚未就绪<span v-if="data.downloaded">，已下载 {{ (data.downloaded/1e6).toFixed(1) }} MB</span>。</p>
      <div v-if="active && data.full">
        <h2>{{ active.code }} · 截至 {{ active.date }} <button @click="active=undefined">收起图表</button></h2>
        <MarketChart batch="archive" :day="active.date" :code="active.code" />
      </div>
      <div class="table-wrap"><table>
        <thead><tr><th>信号日</th><th>排名</th><th>代码</th><th>当时行业</th><th>收盘</th><th>当日</th><th>5 日涨幅</th><th>次日</th><th>3 日后</th><th>5 日后</th></tr></thead>
        <tbody><tr v-for="row in rows" :key="row.date+row.code">
          <td>{{ row.date }}</td><td>{{ row.rank }}</td>
          <td><button v-if="data.full" @click="active=row">{{ row.code }}</button><span v-else>{{ row.code }}</span></td>
          <td>{{ row.sector || '—' }}</td><td>{{ row.price.toFixed(2) }}</td>
          <td :class="tone(row.r)">{{ percent(row.r) }}</td><td :class="tone(row.r5)">{{ percent(row.r5) }}</td>
          <td v-for="(v,j) in row.moves" :key="j" :class="tone(v)">{{ percent(v) }}</td>
        </tr></tbody>
      </table></div>
    </template>
  </section>
</template>

<style scoped>
.archive-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin: 8px 0 16px }
.archive-tools > :is(button, input, select), h2 button {
  border: 1px solid #d4dfec;
  border-radius: 5px;
  padding: 6px 12px;
  color: #205fe4;
  font-size: 14px;
  flex: none;
  background: white;
}
.archive-tools input { width: 140px; color: inherit }
.archive-tools span:first-of-type { margin-right: auto }
.archive-tools button:disabled { cursor: default; color: #65758c }
</style>
