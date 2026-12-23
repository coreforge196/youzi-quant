// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import SelectionDetails from '@/SelectionDetails.vue'
import SelectionReason from '@/SelectionReason.vue'
import type { Selection } from '@/market'

const pick = {
  code: '603370', name: '华新精科', rank: 1, price: 34.96, sector: '电机Ⅱ', r: -4.42865,
  prev: 61.0744, r5: 39.95196, avg: 4.89525, amount: 8.827239, count: 4,
  dates: '2026-12-09 / 2026-12-10 / 2026-12-11 / 2026-12-14'
}
const record: Selection = {
  date: '2026-12-16', id: 'batch', stamp: '', valid: 2, total: 3, issues: {}, picks: [pick]
}
const detail = {
  days: [{date:'2026-12-15', count: 2}, {date:'2026-12-14', count: 2}],
  restored: true,
  rows: [
    { code: '603370', name: '华新精科', dates: ['2026-12-14'], state: '入选', reason:'', rank: 1 },
    { code: '000002', name: '乙', dates: ['2026-12-14'], state: '未入选', reason:'收盘低于2元' },
    { code: '000003', name: '丙', dates: ['2026-12-15'], state: '待核验', reason:'当日日线缺失' }
  ]
}

afterEach(() => vi.unstubAllGlobals())

test('将涨停次数、回调门槛及排序窗口分开说明', () => {
  const view = mount(SelectionReason, { props: { stock: pick, count: 38 } })
  for (const text of ['4 次涨停', '+61.07%', '4.43%', '4.90 亿元', '+39.95%', '第 1 / 38 名']) {
    expect(view.text()).toContain(text)
  }
})

test('能查落选原因、无法核验和池外股票，原始名次不受搜索影响', async () => {
  const request = vi.fn().mockResolvedValue(Response.json(detail))
  vi.stubGlobal('fetch', request)
  const previous = { ...record, id:'old', date:'2026-12-15', picks:[{...pick,code:'000002'}] }
  const view = mount(SelectionDetails, { props: { record, previous } })
  await flushPromises()
  expect(request).toHaveBeenCalledWith('/api/v1/records/batch/explanation', {})
  expect(view.text()).toContain('4 条记录，跨日去重后 3 只')
  expect(view.text()).toContain('新入选 1 只，保留 0 只，移出 1 只')
  expect(view.text()).toContain('已与归档名单核对')
  await view.get('.cause').trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  expect(view.get('tbody').text()).toContain('收盘低于2元')
  await view.get('input').setValue('000003')
  expect(view.get('tbody').text()).toContain('当日日线缺失')
  await view.get('input').setValue('600000')
  expect(view.text()).toContain('池外股票未进入本次筛选')
  await view.get('input').setValue('华新')
  await view.get('td button').trigger('click')
  expect(view.emitted('pick')).toEqual([['603370']])
})

test('切换日期丢弃过期响应，不把其他批次当作当前明细', async () => {
  let respond!: (result: Response) => void
  const request = vi.fn()
    .mockReturnValueOnce(new Promise<Response>(resolve => { respond = resolve }))
    .mockResolvedValueOnce(Response.json({ detail: '无法还原排除原因' }, { status:409 }))
  vi.stubGlobal('fetch', request)
  const view = mount(SelectionDetails, { props:{ record } })
  await view.setProps({ record: { ...record, id:'old', date:'2026-12-15' } })
  await flushPromises()
  respond(Response.json(detail))
  await flushPromises()
  expect(view.get('[role=alert]').text()).toContain('无法还原排除原因')
  expect(view.find('table').exists()).toBe(false)
})
