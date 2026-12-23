// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { nextTick, ref } from 'vue'
import { expect, test } from 'vitest'
import Pagination from '@/Pagination.vue'
import { usePagination } from '@/pagination'

test('共用分页从首条开始，支持跳转、边界处理、改变条数和筛选复位', async () => {
  const items = ref(Array.from({ length: 101 }, (_, i) => i + 1))
  const search = ref('')
  const { rows, pager } = usePagination(() => items.value, [search])
  const view = mount(Pagination, { props: { pager, label: '测试' } })
  const previous = view.get('[aria-label="上一页"]')
  const next = view.get('[aria-label="下一页"]')
  const field = view.get('input')
  expect(previous.attributes('disabled')).toBeDefined()
  expect(rows.value).toHaveLength(10)
  await next.trigger('click')
  expect(rows.value[0]).toBe(11)
  await field.setValue('999')
  expect(rows.value).toEqual([101])
  expect(next.attributes('disabled')).toBeDefined()
  await field.setValue('abc')
  expect(field.element.value).toBe('11')
  await previous.trigger('click')
  expect(rows.value[0]).toBe(91)
  const chooser = view.get('[role="combobox"]')
  await chooser.trigger('click')
  const choices = document.querySelectorAll<HTMLButtonElement>('[role="option"]')
  const fifty = Array.from(choices).find(item => item.textContent?.includes('50 条'))
  expect(fifty).toBeDefined()
  fifty!.click()
  await nextTick()
  expect(document.querySelector('[role="listbox"]')).toBeNull()
  expect(pager.page).toBe(1)
  expect(rows.value).toHaveLength(50)
  await next.trigger('click')
  search.value = '名称'
  expect(pager.page).toBe(1)
  pager.go(3)
  items.value = items.value.slice(0, 51)
  expect(rows.value).toEqual([51])
  items.value = []
  await nextTick()
  expect(rows.value).toEqual([])
  expect(pager.page).toBe(1)
  expect(next.attributes('disabled')).toBeDefined()
  expect(previous.attributes('disabled')).toBeDefined()
})
