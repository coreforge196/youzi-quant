// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import DailyGoals from '@/DailyGoals.vue'

test('周累计达标但有一天未达标时仍显示未通过',()=>{
  const strong={days:5,best:8,worst:0,average:6.4,flat:1,floor:4,goal:4}
  const weeks=[{start:'2026-01-05',end:'2026-01-09',daily:[8,8,8,8,0],total:36.05,index:3,broad:4,floor:false,goal:false}]
  const data={strong,overall:strong,weeks,floor:0,goal:0,best:36.05}
  const view=mount(DailyGoals,{props:{data,reset:'一',market:{complete:1,missing:0,index_end:weeks[0].end}}})
  expect(view.text()).toContain('每天 ≥ 5% 的有 0 周')
  expect(view.get('[aria-label="强行情周逐日收益"]').text()).toContain('+36.05%')
  view.unmount()
})
