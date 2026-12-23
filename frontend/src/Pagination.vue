<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
/** 所有业务数据列表的分页栏，支持输入页码及键盘翻页。 */
import { ref, watch } from 'vue'
import { ChevronLeft, ChevronRight } from 'lucide-vue-next'
import type { Pager } from '@/pagination'

/** 分页状态由所属列表独立维护，名称供辅助技术区分同页的多个列表。 */
const props = defineProps<{ pager: Pager, label: string }>()

const bar = ref<HTMLElement>()
// 长表翻页后从首行开始看，短列表和内部滚动区保持原位置。
watch([() => props.pager.page, () => props.pager.size], () => {
  const table = bar.value?.previousElementSibling
  if (table?.classList.contains('table-wrap') && table.getBoundingClientRect().top < 0) {
    table.scrollIntoView?.({ block: 'start' })
  }
}, { flush: 'post' })

function jump(event: Event) {
  const field = event.target as HTMLInputElement
  if (/^\d+$/.test(field.value)) props.pager.go(Number(field.value))
  field.value = String(props.pager.page)
}
</script>

<template>
  <nav ref="bar" class="pagination" :aria-label="label+'分页'">
    <span class="count">共 {{ pager.total.toLocaleString() }} 条</span>
    <SelectField>
      <select aria-label="每页条数" :value="pager.size" @change="pager.resize(Number(($event.target as HTMLSelectElement).value))">
        <option v-for="n in pager.sizes" :key="n" :value="n">{{ n }} 条/页</option>
      </select>
    </SelectField>
    <button type="button" aria-label="上一页" :disabled="pager.page<=1" @click="pager.go(pager.page-1)">
      <ChevronLeft :size="16"/>
    </button>
    <input aria-label="当前页" data-hint="输入页码后按回车跳转" inputmode="numeric"
      :value="pager.page" :disabled="pager.pages<=1"
      @focus="($event.target as HTMLInputElement).select()" @change="jump"
      @keydown.enter.prevent="jump" @keydown.escape="($event.target as HTMLInputElement).value=String(pager.page)"
      @keydown.left.prevent="pager.go(pager.page-1)" @keydown.right.prevent="pager.go(pager.page+1)">
    <span>/ {{ pager.pages }}</span>
    <button type="button" aria-label="下一页" :disabled="pager.page>=pager.pages" @click="pager.go(pager.page+1)">
      <ChevronRight :size="16"/>
    </button>
  </nav>
</template>

<style scoped>
.pagination { display:flex; align-items:center; justify-content:flex-end; flex-wrap:wrap; gap:7px;
  padding:12px 10px; border-top:1px solid var(--border); background:var(--panel);
  color:var(--muted); font-size:12px; white-space:nowrap }
.count { margin-right:auto }
button,select,input { height:30px; border:1px solid var(--border); border-radius:6px;
  background:var(--panel); color:var(--ink); font:inherit }
button { width:30px }
select { padding:0 4px }
input { width:40px; text-align:center; font-weight:600; color:var(--accent) }
button:disabled { opacity:.45 }
button:not(:disabled):hover,select:hover,input:not(:disabled):hover { color:var(--accent); border-color:var(--accent) }
@media(max-width:480px) {
  .pagination { padding:9px 5px; gap:4px }
  input { width:34px }
  select { padding:0 }
}
</style>
