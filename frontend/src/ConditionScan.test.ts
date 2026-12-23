// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import ConditionScan from '@/ConditionScan.vue'
import { compare, explainFailure, templates, ratioText, type ScanRow } from '@/filters'
import type { Selection } from '@/market'

const rows: ScanRow[] = [
  { code:'000001', name:'甲', rank:1, base:true, reason:'' },
  { code:'600002', name:'乙', rank:null, base:true, reason:'成交量未低于设定倍数' },
  { code:'600003', name:'丙', rank:2, base:false, reason:'' }
]
const record: Selection = {
  id:'a'.repeat(32), date:'2026-12-16', stamp:'', valid:3, total:3, issues:{}, picks:[]
}

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

test('区分交集和两个方向的差集，保留空结果', () => {
  const groups = compare(rows)
  expect(groups.共同入选).toEqual([rows[0]])
  expect(groups.仅原版).toEqual([rows[1]])
  expect(groups.仅本次).toEqual([rows[2]])
  expect(compare([]).本次入选).toEqual([])
})

test('解释同一只股票符合放量上涨却没有通过默认回调的原因', () => {
  const row = { ...rows[2], r:5, base_reason:'当日涨跌幅超出区间' }
  expect(explainFailure(row, templates.放量上涨, true)).toContain('5.00%，强势回调要求当天下跌 1%～5%')
})

test('量能临界值不会误示为等量', () => {
  expect(ratioText(undefined, 1)).toBe('—')
  expect(ratioText(0.99999, 1)).toBe('<1')
  expect(ratioText(1, 1)).toBe('1.000')
  expect(ratioText(1.50001, 1.5)).toBe('>1.5')
})

test('只对所选批次试算，条件改变时清空旧名单，保存的条件可恢复', async () => {
  const request = vi.fn(async (path: string, options: RequestInit) => {
    if (path.endsWith('/coverage')) return Response.json({full:true, last:'2026-09-24'})
    return Response.json({ ...JSON.parse(String(options.body)), date:record.date, rows })
  })
  vi.stubGlobal('fetch', request)
  const mountPage = () => mount(ConditionScan, { props:{records:[record]} })
  const view = mountPage()
  await flushPromises()
  expect(request.mock.calls[0][0]).toBe('/api/v1/scan')
  expect(request.mock.calls[0][1].method).toBe('POST')
  expect(JSON.parse(String(request.mock.calls[0][1].body))).toMatchObject({
    batch:record.id, filters:{ volume:'below', limit_up:true }
  })
  await view.findAll('.comparison button')[3].trigger('click')
  expect(view.get('.evidence').text()).toContain('成交量未低于设定倍数')
  await view.get('[aria-label="成交量倍数"]').setValue('0.8')
  expect(view.find('.comparison').exists()).toBe(false)
  await view.get('form').trigger('submit')
  await flushPromises()
  await view.get('.actions button').trigger('click')
  expect(view.get('dialog').text()).toContain('另存筛选方案')
  await view.get('.save').trigger('submit')
  expect(view.get('dialog [role="alert"]').text()).toContain('未使用的方案名称')
  await view.get('[aria-label="方案名称"]').setValue('量能测试')
  await view.get('.save').trigger('submit')
  expect(view.find('dialog').exists()).toBe(false)
  view.unmount()
  const second = mountPage()
  await flushPromises()
  await second.get('[aria-label="我的方案"]').setValue('量能测试')
  expect((second.get('[aria-label="成交量倍数"]').element as HTMLInputElement).value).toBe('0.8')
  second.unmount()
})
