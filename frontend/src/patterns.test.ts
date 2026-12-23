import { expect, test } from 'vitest'
import { pattern, transitions } from '@/patterns'

test('突破价取自此前区间，确认价不使用次日，回踩锚定突破前的箱体', () => {
  const values = [...Array(19).fill(10),10.8]
  const signal = pattern(values)
  expect(signal).toMatchObject({ name:'箱体突破', signal:'买点观察', pressure:10, trigger:10.8 })
  values.push(10.2)
  expect(pattern(values)).toMatchObject({ name:'突破回踩', invalid:10, trigger:10.8 })
  expect(pattern(values.slice(0,20))).toEqual(signal)
  expect(pattern([...values, 8])?.name).toBe('跌破支撑')
})

test('急涨超过宽幅区间前高不误报震荡，也不产生箱体买点',()=>{
  const prices=[...Array(15).fill(5.32),6.78,7.46,7.74,7.45,8.2]
  const current=pattern(prices)
  expect(current).toMatchObject({name:'宽幅区间创新高',pressure:7.74,signal:'继续观察'})
  expect(current?.scenario).toContain('守住前高')
  expect(current?.reason).not.toContain('尚未出现突破')
})

test('历史标记只在切换时出现，追加未来行情不改变旧标记',()=>{
  const past=[...Array(19).fill(10),10.8,10.2]
  const marks=transitions(past)
  expect(marks.map(p=>p.signal)).toEqual(['买点观察'])
  const later=transitions([...past,8,7])
  expect(later.filter(p=>p.index<past.length)).toEqual(marks)
  expect(later.at(-1)?.signal).toBe('卖点预警')
})

test('回调、转弱、震荡和缺少行情分别处理', () => {
  const rising = Array.from({ length:19 }, (_,i) => 10 + i*0.2)
  expect(pattern([...rising,13.5])?.name).toBe('突破回踩')
  rising[8] = 15
  expect(pattern([...rising,13.5])?.name).toBe('上升趋势回调')
  expect(pattern([...rising,12])?.signal).toBe('卖点预警')
  expect(pattern(Array(20).fill(10))?.signal).toBe('继续观察')
  expect(pattern(rising)).toBeUndefined()
  expect(pattern([...rising,NaN])).toBeUndefined()
})
