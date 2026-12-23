// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import EmaStudy from '@/EmaStudy.vue'

test('按方案合并分段结果，压力费用同步切换早期和后期',async()=>{
  const results=[true,false].flatMap(stress=>['2017','2024'].map(start=>({
    start,end:'2026',stress,key:'model',strategy:'回归',total:(stress?-5:5)+(start==='2017'?1:0),
    closed:5,annual:1,win:40,fees:123,drawdown:-3,floor:0,goal:0,
  })))
  const view=mount(EmaStudy,{props:{report:{end:'2026',folds:40,total:99,weeks:3,results}}})
  const table=view.get('tbody')
  expect(view.text()).toContain('0.08% / 0.13%')
  expect(table.text()).toContain('+6.00%')
  await view.findAll('button')[1].trigger('click')
  expect(table.text()).toContain('-4.00%')
  expect(table.text()).toContain('-5.00%')
  expect(view.text()).toContain('0.18% / 0.23%')
  view.unmount()
})
