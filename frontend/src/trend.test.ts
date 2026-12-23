// @vitest-environment jsdom
import { expect, test } from 'vitest'
import { mount } from '@vue/test-utils'
import TrendLine from '@/TrendLine.vue'
import { describeTrend } from '@/trend'
import type { Bar } from '@/market'

test('图中只统计选定区间，均量基准不含最后一天成交量', () => {
  const rows: Bar[] = Array.from({ length: 21 }, (_, i) => [
    String(i), i === 0 ? 100 : i === 5 ? 20 : 10, 10, 20, 8, i === 20 ? 300 : 100
  ])
  const result = describeTrend(rows, 20)!
  expect(result.ratio).toBe(3)
  expect(result.count).toBe(20)
  expect(result.change).toBe(0)
  expect(result.drop).toBe(50)
  expect(result.deviation).toBeCloseTo((10 / 10.5 - 1) * 100)
  expect(describeTrend(rows, 60)?.drop).toBe(90)
  expect(describeTrend(rows, 60)?.count).toBe(21)
  expect(describeTrend(rows, 60)?.ratio).toBe(3)
  rows[17][5] = 0
  expect(describeTrend(rows, 20)?.ratio).toBeNull()
})

test('缺少成交量或历史不足时不输出推算值', () => {
  expect(describeTrend([], 20)).toBeUndefined()
  expect(describeTrend([['a', 1]], 20)).toBeUndefined()
  const result = describeTrend([['a', 2], ['b', 3]], 60)!
  expect(result.change).toBe(50)
  expect(result.ratio).toBeNull()
  expect(result.deviation).toBeNull()
  expect(result.summary).toContain('成交量数据不足')
})

test('趋势图适配平盘、下跌、无效和缺少数据', async () => {
  const view = mount(TrendLine, { props: { prices: [5, 5, 5] } })
  expect(view.get('polyline').attributes('points')).toBe('2,15 38,15 74,15')
  await view.setProps({ prices: [4, 3] })
  expect(view.get('svg').classes()).toContain('down')
  expect(view.get('svg').attributes('aria-label')).toContain('-25.00%')
  await view.setProps({ prices: [4, 5] })
  expect(view.get('svg').classes()).toContain('up')
  for (const prices of [[4], [0, 1], [NaN, 3], []]) {
    await view.setProps({ prices })
    expect(view.find('svg').exists()).toBe(false)
  }
})
