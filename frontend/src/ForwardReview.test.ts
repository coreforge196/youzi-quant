// @vitest-environment jsdom
/** 使用隔离响应检查前瞻展示和只读边界，不写入交易记录。 */
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import ForwardReview from '@/ForwardReview.vue'

const empty = { signals:2, bought:0, closed:0, remaining:0, total:null, win:null, drawdown:null }
const review = {
  state:'ready', reason:'', after:'2026-12-18', through:'2027-01-08',
  days:12, covered:9, missing:1, late:1, invalid:1,
  flow:{ signals:4, bought:3, closed:2, remaining:1, total:4.02, win:50, drawdown:-1.23 },
  discount:empty,
}

afterEach(() => vi.unstubAllGlobals())

test.each([
  ['waiting','等待次日核验行情。','status'],
  ['blocked','行情核验不一致，已暂停统计。','alert'],
])('核验状态 %s 展示原因、规则和起点，不沿用历史收益', async (state, reason, role) => {
  const request = vi.fn(async () => Response.json({
    ...review, state, reason, days:0, through:null, flow:null, discount:null,
  }))
  vi.stubGlobal('fetch', request)
  const view = mount(ForwardReview)
  expect(view.get('[role=status]').text()).toContain('正在核对')
  await flushPromises()
  expect(view.get('[role='+role+']').text()).toBe(reason)
  expect(view.find('table').exists()).toBe(false)
  expect(view.text()).not.toContain('0.00%')
  expect(view.text()).toContain('2026-12-18 之后')
  expect(view.text()).toContain('09:15')
  expect(view.text()).toContain('主板上涨占比超过 70%')
  expect(view.text()).toContain('两组各平仓满 40 笔')
  expect(view.find('dialog').exists()).toBe(false)
  expect(request).toHaveBeenCalledWith('/api/v1/flow/forward', {})
  expect(request).toHaveBeenCalledTimes(1)
  view.unmount()
})

test('展示有效日覆盖率和未覆盖原因，未买入不展示零收益，排序不请求新数据', async () => {
  const request = vi.fn(async () => Response.json(review))
  vi.stubGlobal('fetch', request)
  const view = mount(ForwardReview)
  await flushPromises()
  expect(view.text()).toContain('行情核验至 2027-01-08')
  expect(view.get('dl').text()).toContain('75.0%')
  expect(view.get('dl').text()).toContain('9 / 12 日')
  expect(view.findAll('dt').map(item=>item.text())).toEqual(['有效快照覆盖率','缺失','迟到','核验无效'])
  const [primary, candidate] = view.findAll('tbody tr')
  expect(primary.get('[data-field="方法"]').text()).toBe('逆势补位')
  expect(primary.get('[data-field="累计净收益"]').text()).toBe('+4.02%')
  expect(primary.get('[data-field="平仓胜率"]').text()).toBe('50.00%')
  expect(primary.get('[data-field="最大回撤"]').text()).toBe('-1.23%')
  expect(primary.get('[data-field="平仓与持仓"]').text()).toBe('2 / 1')
  expect(candidate.get('[data-field="方法"]').text()).toBe('普涨低吸')
  expect(candidate.get('[data-field="累计净收益"]').text()).toBe('未买入')
  expect(candidate.get('[data-field="平仓胜率"]').text()).toBe('—')
  expect(candidate.get('[data-field="最大回撤"]').text()).toBe('—')
  expect(view.get('[aria-label="前瞻账户对照分页"]').text()).toContain('共 2 条')
  await view.get('thead [aria-label="信号，升序排列"]').trigger('click')
  expect(view.get('[data-field="方法"]').text()).toBe('普涨低吸')
  expect(request).toHaveBeenCalledTimes(1)
  view.unmount()
})

test('未平仓只显示估值，已平仓零胜率保留为零，双方未都满 40 笔时继续观察', async () => {
  const flow = { ...empty, signals:40, bought:40, closed:40, total:-11, win:0, drawdown:-11 }
  const discount = { ...empty, bought:1, remaining:1, total:-.5, drawdown:-.5 }
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ ...review, days:60, covered:57, flow, discount })))
  const view = mount(ForwardReview)
  await flushPromises()
  expect(view.findAll('[data-field="平仓胜率"]').map(item=>item.text())).toEqual(['0.00%','—'])
  expect(view.findAll('[data-field="累计净收益"]')[1].text()).toBe('-0.50%')
  expect(view.text()).toContain('两组各平仓满 40 笔后复核')
  view.unmount()
})

test('读取失败及缺组时允许重试，无有效快照时不展示结果', async () => {
  const request = vi.fn()
    .mockRejectedValueOnce(new Error('网络中断'))
    .mockResolvedValueOnce(Response.json({ ...review, discount:null }))
    .mockResolvedValueOnce(Response.json({ ...review, covered:0, missing:10, flow:empty }))
  vi.stubGlobal('fetch', request)
  const view = mount(ForwardReview)
  await flushPromises()
  for (let i=0; i<2; i++) {
    expect(view.get('[role=alert]').text()).toContain('读取失败')
    expect(view.find('table').exists()).toBe(false)
    await view.get('button').trigger('click')
    await flushPromises()
  }
  expect(view.get('[role=status]').text()).toContain('暂无有效快照')
  expect(view.find('table').exists()).toBe(false)
  expect(request).toHaveBeenCalledTimes(3)
  view.unmount()
})
