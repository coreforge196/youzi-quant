import { expect, test } from 'vitest'
import { candleTone, mean, percent, tone, type Bar } from '@/market'

test('日 K 和成交量同色，按开收关系区分红绿和平盘', () => {
  expect(candleTone(7.2,7.9)).toBe('red')
  expect(candleTone(7.8,7.2)).toBe('down')
  expect(candleTone(7.2,7.2)).toBe('muted')
})

test('不足窗口留空，后续日线不改变已知均线', () => {
  const bars: Bar[] = [['12-14', 8.38], ['12-15', 8.28]]
  expect(mean(bars, 2)[0]).toBeNull()
  expect(mean(bars, 2)[1]).toBeCloseTo(8.33)
  expect(mean([...bars, ['12-16', 999]], 2).slice(0, 2)).toEqual(mean(bars, 2))
})

test('未到期与零涨幅分开，红涨绿跌', () => {
  expect(percent(null)).toBe('—')
  expect(percent(0)).toBe('0.00%')
  expect(percent(1)).toBe('+1.00%')
  expect(tone(-1)).toBe('down')
  expect(tone(1)).toBe('up')
  expect(tone(null)).toBe('')
})
