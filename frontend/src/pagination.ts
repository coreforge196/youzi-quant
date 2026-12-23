/** 所有列表共用的页码、边界处理和本地切片。 */
import { computed, reactive, ref, watch, type WatchSource } from 'vue'

export const pageSizes = [10, 20, 50, 100]

export function usePager(count: () => number, resetOn: WatchSource[] = [], initialSize = 10) {
  const page = ref(1)
  const sizes = initialSize === 3 ? [3, ...pageSizes] : pageSizes
  const size = ref(sizes.includes(initialSize) ? initialSize : sizes[0])
  const total = computed(count)
  const pages = computed(() => Math.max(1, Math.ceil(total.value / size.value)))
  const start = computed(() => (page.value - 1) * size.value)

  function go(value: number) {
    if (Number.isSafeInteger(value)) page.value = Math.min(pages.value, Math.max(1, value))
  }

  function resize(value: number) {
    if (!sizes.includes(value)) return
    size.value = value
    go(1)
  }

  watch(pages, () => go(page.value), { flush: 'sync' })
  if (resetOn.length) watch(resetOn, () => go(1), { flush: 'sync' })
  return reactive({ page, size, sizes, total, pages, start, go, resize })
}

export type Pager = ReturnType<typeof usePager>

export function usePagination<T>(items: () => readonly T[], resetOn: WatchSource[] = [], initialSize = 10) {
  const pager = usePager(() => items().length, resetOn, initialSize)
  const rows = computed(() => items().slice(pager.start, pager.start + pager.size))
  return { pager, rows }
}
