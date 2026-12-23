import { test, expect } from 'vitest'
import { useSorting } from '@/sorting'
import { usePagination } from '@/pagination'

test('全量排序后分页，空值始终最后，不改变原始排名，第三次点击还原', () => {
  const original = [null, 4, 1, 3, 5, 7, 2, 8, 6, 12, 11, 10]
  const { sort, sorted, order } = useSorting(()=>original,{ 价格:n=>n })
  const { rows, pager } = usePagination(()=>sorted.value, [order])
  pager.go(2)
  sort.toggle('价格')
  expect(pager.page).toBe(1)
  expect(rows.value[0]).toBe(1)
  sort.toggle('价格')
  expect(rows.value[0]).toBe(12)
  expect(sorted.value.at(-1)).toBeNull()
  sort.toggle('价格')
  expect(rows.value[0]).toBeNull()
  expect(original[1]).toBe(4)
})
