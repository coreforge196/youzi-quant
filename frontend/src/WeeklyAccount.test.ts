// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import WeeklyAccount, { type AccountReport } from '@/WeeklyAccount.vue'

test('当周未结束不计入达标周，切换费用和账本的视图',async()=>{
  const span = {start:'2026-12-07',end:'2026-12-11',opening:40000,balance:40000,total:0,profit:0}
  const week = {...span,target:56000,days:5,reached:false}
  const summary = {...span,drawdown:0,closed:0,win:null}
  const weekly = {count:1,hits:0,positive:0,passed:false,target:40,median:0,best:week,worst:week,
    weeks:[week],pending:{...week,end:'2026-12-14',days:1},rolling_count:2,rolling_hits:0,rolling_best:week}
  const report:AccountReport = {capital:40000,days:[span.start,span.end],threshold:0.5,
    results:[false,true].map(stress=>({...summary,stress,weekly,strategy:'规则',annual:null,
      balance:stress?39999:40000,realized:0,floating:0,fees:0,remaining:0,curve:[],history:summary,recent:null,yearly:[summary]}))}
  const view=mount(WeeklyAccount,{props:{report},global:{stubs:{EquityChart:true}}})
  expect(view.get('.headline').text()).toContain('0 / 1 周')
  expect(view.get('.pending').text()).toContain('2026-12-14')
  expect(view.get('[aria-label="账户周度明细"] tbody').text()).toContain('56,000.00')
  await view.get('.tools > button:last-of-type').trigger('click')
  expect(view.get('.headline').text()).toContain('39,999.00')
  await view.findAll('.tabs button')[1].trigger('click')
  await view.get('[aria-label="账户方案对比"] tbody button').trigger('click')
  expect(view.get('[aria-label="账户分年表现"]').text()).toContain('2026-12-07')
  view.unmount()
  const updated = mount(WeeklyAccount,{props:{report:{...report,results:report.results.map(row=>({...row,
    monthly:{count:1,hits:0,passed:false,target:30,pending:null,months:[{...week,target:52000}]}
  }))}},global:{stubs:{EquityChart:true}}})
  expect(updated.get('.headline').text()).toContain('0 / 1 月')
  await updated.findAll('.tabs button').find(button=>button.text()==='月度明细')!.trigger('click')
  expect(updated.get('[aria-label="账户月度明细"] tbody').text()).toContain('52,000.00')
  updated.unmount()
})
