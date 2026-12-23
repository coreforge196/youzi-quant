<script setup lang="ts" generic="T">
/** 小型业务表格复用排序、分页与空状态。单元格由各业务页面格式化。 */
import { watch } from 'vue'
import { useSorting } from '@/sorting'
import { usePagination } from '@/pagination'
import SortMenu from '@/SortMenu.vue'
import SortLabel from '@/SortLabel.vue'
import Pagination from '@/Pagination.vue'

const props = defineProps<{
  label: string
  items: readonly T[]
  fields: Record<string, (item: T) => string | number | undefined | null>
  identify: (item: T) => string | number
  reset?: string | number
  empty?: string
  actionLabel?: string
  initialSize?: number
  mobileSort?: boolean
}>()
const emit = defineEmits<{ pageRows: [rows:T[]] }>()
const { sorted, sort, order } = useSorting(() => props.items, props.fields)
const { rows, pager } = usePagination(() => sorted.value, [order, () => props.reset], props.initialSize)
watch(rows, value => emit('pageRows', value))
</script>

<template>
  <div class="mobile-sort actions" v-if="mobileSort"><SortMenu :sort="sort"/></div>
  <div class="table-wrap">
    <table :aria-label="label">
      <thead><tr>
        <th v-for="name in sort.labels" :key="name"><SortLabel :sort="sort" :label="name"/></th>
        <th v-if="$slots.actions">{{ actionLabel || '操作' }}</th>
      </tr></thead>
      <tbody>
        <tr v-for="row in rows" :key="identify(row)">
          <td v-for="name in sort.labels" :key="name" :data-field="name">
            <slot :name="name" :row="row">{{ fields[name](row) ?? '—' }}</slot>
          </td>
          <td v-if="$slots.actions"><slot name="actions" :row="row"/></td>
        </tr>
      </tbody>
    </table>
    <p v-if="!rows.length" class="empty">{{ empty || '暂无'+label }}</p>
  </div>
  <Pagination :pager="pager" :label="label"/>
</template>

<style scoped>
@media(min-width:601px) { .mobile-sort { display:none } }
.mobile-sort { padding:0 12px 10px }
th { background:var(--tint) }
td { font-size:13px }
</style>
