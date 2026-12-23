// @vitest-environment jsdom
/** 构造接口响应验证研究窗口不会发出交易请求，且缺包不沿用上次排名。 */
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import StrengthPreview from '@/StrengthPreview.vue'
import type { Status } from '@/market'

const status:Status = { latest:null, jobs:[] }
const row = {
  code:'600001', name:'样本甲', price:6, change:.02, score:-.2,
  flow_rank:4, rank:1, industry_rank:2, industry_size:30, burst_days:1,
  attribution:{ base:.1, factors:Array.from({length:38}, (_,i)=>({
    name:'因子'+i, unit:'', value:2, contribution:i===0 ? -.3 : 0,
  })) },
}
const report = {
  ready:true, day:'2026-12-18', samples:1000, trained_through:'2026-09-30',
  fields:38, quarter:'2026Q4', strong:20, breadth:.5, items:[row],
}

afterEach(() => vi.unstubAllGlobals())

test('未过半仅试算，单只隐藏排名，打开真实模型归因位置，刷新缺包清除旧名单', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(report))
    .mockResolvedValueOnce(Response.json({ day:report.day, close:6, technical:{length:42,rsi6:45.67} }))
    .mockResolvedValueOnce(Response.json({ ready:false, reason:'缺少模型包', items:[] }))
  vi.stubGlobal('fetch',fetch)
  const view = mount(StrengthPreview,{ props:{ status } })
  await flushPromises()
  expect(view.text()).toContain('大盘条件未通过')
  expect(view.text()).toContain('缺少同组对手')
  expect(view.get('[data-field="模型排名"]').text()).toBe('—')
  expect(view.get('[data-field="择优分"]').text()).toBe('-0.20000')
  expect(view.get('.symbol').attributes('href')).toBe('#quotes?code=600001&day=2026-12-18')
  await view.get('.ranking tbody button').trigger('click')
  expect(view.get('dialog').text()).toContain('基准分加上各项 SHAP 贡献得到择优分')
  expect(view.get('dialog').text()).toContain('共 38 条')
  await flushPromises()
  expect(view.get('.readings').text()).toContain('45.67')
  await view.get('dialog').trigger('cancel')
  await view.get('.preview button:last-child').trigger('click')
  await flushPromises()
  expect(view.get('[role=alert]').text()).toContain('缺少模型包')
  expect(view.find('.ranking').exists()).toBe(false)
  expect(fetch.mock.calls.map(args=>args[0])).toEqual(['/api/v1/flow/strength','/api/v1/outlook/600001/2026-12-18','/api/v1/flow/strength'])
  view.unmount()
})

test('同日多只保留原名次作对照，换日后空池不递补', async () => {
  const items = [row,{ ...row, rank:2, flow_rank:1, code:'600002', name:'样本乙', score:-.3 }]
  vi.stubGlobal('fetch',vi.fn().mockResolvedValueOnce(Response.json({ ...report, breadth:.6, items }))
    .mockResolvedValueOnce(Response.json({ ...report, breadth:.6, items:[] })))
  const view = mount(StrengthPreview,{ props:{ status } })
  await flushPromises()
  expect(view.text()).toContain('研究排名第一')
  expect(view.get('[data-field="原量价排名"]').text()).toBe('4')
  expect(view.get('[data-field="模型排名"]').text()).toBe('1')
  await view.setProps({status:{ ...status, market_cutoff:'2026-12-21' }})
  await flushPromises()
  expect(view.text()).toContain('暂无可评分')
  expect(view.text()).not.toContain('样本甲')
  view.unmount()
})
