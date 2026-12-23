<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
/** 按信号日和排名浏览归档，跨页定位对应的个股图表。 */
import { computed, ref } from 'vue'
import { Search } from 'lucide-vue-next'
import Pagination from '@/Pagination.vue'
import SortMenu from '@/SortMenu.vue'
import SortLabel from '@/SortLabel.vue'
import { useSorting } from '@/sorting'
import { usePagination } from '@/pagination'
import { percent, tone, type Selection } from '@/market'

const props = defineProps<{ records: Selection[] }>()
defineEmits<{ select: [id: string, code: string] }>()
const date = ref('')
const query = ref('')
const filtered = computed(() => {
  const keyword = query.value.trim()
  return props.records.filter(record => !date.value || record.date === date.value)
    .flatMap(record => record.picks
      .filter(pick => (pick.code + pick.name).includes(keyword))
      .map(pick => ({ record, pick })))
})
const { sorted, order, sort } = useSorting(() => filtered.value, {
  信号日: r => r.record.date, 股票: r => r.pick.name, 排名: r => r.pick.rank, 信号收盘: r => r.pick.price,
  次日: r => r.pick.moves?.[0], '3 日后': r => r.pick.moves?.[1], '5 日后': r => r.pick.moves?.[2], 归档时间: r => r.record.stamp
})
const { rows, pager } = usePagination(() => sorted.value, [order, date, query])
</script>

<template>
  <section>
    <div class="list-filters">
      <SelectField>
        <select v-model="date" aria-label="信号日期">
          <option value="">全部日期</option>
          <option v-for="r in records" :key="r.id" :value="r.date">{{ r.date }} · {{ r.picks.length }} 只</option>
        </select>
      </SelectField>
      <label class="search"><Search :size="15"/><input v-model="query" type="search" aria-label="搜索选股记录" placeholder="股票名称或代码"></label>
      <SortMenu :sort="sort"/>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr>
          <th v-for="label in sort.labels" :key="label"><SortLabel :sort="sort" :label="label"/></th><th>操作</th>
        </tr></thead>
        <tbody>
          <tr v-for="{record,pick} in rows" :key="record.id+':'+pick.code">
            <td>{{ record.date }}</td>
            <td><strong>{{ pick.name }}</strong> <small>{{ pick.code }}</small></td>
            <td data-label="排名">{{ pick.rank }}</td><td data-label="收盘">{{ pick.price.toFixed(2) }}</td>
            <td v-for="(move,i) in pick.moves ?? [null,null,null]" :key="i"
              :data-label="['次日','3 日后','5 日后'][i]" :class="tone(move)">{{ percent(move) }}</td>
            <td data-label="归档">{{ record.stamp || '历史样例' }}</td>
            <td><button @click="$emit('select', record.id, pick.code)">查看走势</button></td>
          </tr>
          <tr v-if="!rows.length"><td colspan="9" class="empty">{{ !records.length ? '暂无选股记录' : query ? '没有匹配的股票' : '所选日期没有入选股票' }}</td></tr>
        </tbody>
      </table>
    </div>
    <Pagination :pager="pager" label="选股记录"/>
  </section>
  <footer v-if="records.length">
    每日展示最后一次归档，按当前价格范围查看。后续涨跌按交易日及昨收参考价复合计算，未到期或缺少行情显示 —，仅供观察。
  </footer>
</template>

<style scoped>
.search { max-width:240px }
small { color:var(--muted); margin-left:6px }
.empty { text-align:center; padding:40px }
@media(max-width:760px) {
  .list-filters { padding:12px; gap:8px }
  .list-filters select { padding:0 4px; max-width:48% }
  .search { flex:1; min-width:120px }
  table, tbody { display:block }
  thead { display:none }
  tr { display:grid; grid-template-columns:repeat(3,1fr); gap:10px 4px; padding:14px; border-top:1px solid var(--border) }
  td { padding:0; border:none; font-size:13px; text-align:left }
  td[data-label]::before { content:attr(data-label); color:var(--muted); font-size:12px; margin-right:5px }
  td:first-child { grid-row:2; color:var(--muted) }
  td:nth-child(2) { grid-area:1/1/2/3; align-self:center; font-size:15px }
  td:nth-child(8),td.empty { grid-column:1/-1; color:var(--muted); font-size:12px }
  td:last-child:not(.empty) { grid-area:1/3/2/4; text-align:right }
  td:nth-child(3),td:nth-child(6) { text-align:center }
  td:nth-child(4),td:nth-child(7) { text-align:right }
}
</style>
