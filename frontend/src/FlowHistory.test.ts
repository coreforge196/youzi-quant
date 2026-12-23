// @vitest-environment jsdom
/** 选股历史只展示已保存的信号，不把没有信号的日期误认为成交记录。 */
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import FlowHistory from '@/FlowHistory.vue'

afterEach(() => vi.unstubAllGlobals())

test('选股记录可刷新，保留无入选原因和首名日期', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(Response.json([
      { day:'2026-12-11', code:'600001', name:'测试甲', price:5, reason:'趋势通过' },
      { day:'2026-12-14', code:null, name:null, price:null, reason:'行业未达标' },
    ]))
  vi.stubGlobal('fetch', fetch)
  const view = mount(FlowHistory, { props: { status: { latest:null, jobs:[] } } })
  await flushPromises()
  expect(fetch).toHaveBeenCalledWith('/api/v1/flow/history', {})
  expect(view.text()).toContain('暂无选股记录')
  await view.get('.list-filters button').trigger('click')
  await flushPromises()
  expect(view.get('a[href^="#quotes"]').attributes('href')).toBe('#quotes?code=600001&day=2026-12-11')
  expect(view.text()).toContain('5.00 元')
  expect(view.text()).toContain('行业未达标')
  expect(view.text()).toContain('无入选')
  view.unmount()
})
