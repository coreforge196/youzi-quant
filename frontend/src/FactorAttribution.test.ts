// @vitest-environment jsdom
/** 仅用构造的分值验证展示逻辑，不涉及模型训练与行情写入。 */
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import FactorAttribution from '@/FactorAttribution.vue'
import type { FlowCandidate } from '@/flow'

const candidate: FlowCandidate = {
  code:'600001', name:'测试甲', price:5.25, change:.02, sector:.6, trend:true,
  checks:[true,true,false,true], change5:.05, multiple:.82, ma20:.03, peak:-.01,
  score:.0321, growth:.2, rank:2, state:'watch', reason:'条件通过',
  attribution:{
    base:.0421,
    factors:[
      { name:'量比', value:.82, unit:'倍', contribution:.02 },
      { name:'行业上涨占比', value:60, unit:'%', contribution:-.03 },
      { name:'缺失指标', value:null, unit:'元', contribution:0 }
    ]
  }
}

test('正负贡献按绝对值降序，基准、原分与差值独立显示，输入单位不重复换算', () => {
  const view = mount(FactorAttribution, { props:{ row:candidate } })
  expect(view.findAll('dd').map(item => item.text())).toEqual(['0.03210','0.04210','-0.01000'])
  expect(view.text()).toContain('不能当作收益率、胜率或买卖门槛')
  const rows = view.findAll('tbody tr')
  expect(rows.map(row => row.get('[data-field="因子"]').text())).toEqual(['行业上涨占比','量比','缺失指标'])
  expect(rows.map(row => row.get('[data-field="当日值"]').text())).toEqual(['60%','0.82 倍','缺失'])
  expect(rows[0].get('.lower').text()).toContain('-0.03000')
  expect(rows[1].get('.raise').text()).toContain('+0.02000')
  expect(rows[2].get('[data-field="贡献分"]').text()).toBe('0.00000')
  expect(candidate.attribution!.factors[0].name).toBe('量比')
  view.unmount()
})

test('区分无评分、已评分后落选和旧记录缺失解释，零分不误作未评分', async () => {
  const filtered: FlowCandidate = {
    ...candidate, state:'filtered', reason:'四项趋势条件未满足三项', growth:null, rank:null, score:null
  }
  const view = mount(FactorAttribution, { props:{ row:filtered } })
  expect(view.text()).toContain('未参与量价评分')
  expect(view.text()).toContain(filtered.reason)
  expect(view.find('table').exists()).toBe(false)
  const scored = { ...filtered, score:0, growth:-.01, reason:'预测扣费净增长未超过零' }
  await view.setProps({ row:{ ...scored, attribution:{ ...candidate.attribution!, base:.01 } } })
  expect(view.get('dd').text()).toBe('0.00000')
  expect(view.text()).toContain('已评分，未通过筛选')
  expect(view.text()).toContain(scored.reason)
  expect(view.find('table').exists()).toBe(true)
  for (const attribution of [undefined, null, { base:0, factors:[] }]) {
    await view.setProps({ row:{ ...scored, attribution } })
    expect(view.text()).toContain('暂时无法解释评分')
    expect(view.find('table').exists()).toBe(false)
    expect(view.findAll('dd')).toHaveLength(1)
  }
  view.unmount()
})

test('排序和翻页共用同一贡献刻度，微小贡献保留方向', async () => {
  const factors = Array.from({ length:11 }, (_, i) => ({
    name:'测试因子' + i, value:i, unit:'只', contribution:i === 0 ? -.0000004 : i / 1000
  }))
  const row = { ...candidate, score:.0549996, attribution:{ base:0, factors } }
  const view = mount(FactorAttribution, { props:{ row } })
  expect(view.findAll('tbody tr')).toHaveLength(10)
  const width = () => Number(view.get('tbody rect').attributes('width'))
  expect(width()).toBe(50)
  await view.get('[aria-label="下一页"]').trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  expect(view.get('tbody .lower b').text()).toBe('-4.0e-7')
  expect(width()).toBeCloseTo(.002, 5)
  await view.get('[aria-label="贡献分，升序排列"]').trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(10)
  expect(width()).toBeCloseTo(.002, 5)
  await view.get('[aria-label="贡献分，降序排列"]').trigger('click')
  expect(width()).toBe(50)
  view.unmount()
})
