// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import FullModelReport, { type FullReport } from '@/FullModelReport.vue'

test('单笔收益按最高优先，零成交不显示胜率，短期收益不年化', async () => {
  const trade = {code:'600001',signal:'2025-01-02',entry:'2025-01-03',exit:'2025-01-06',held:1,net:42}
  const stats = {best:trade,worst:-12,closed:100,between:1,above:0,skipped:0}
  const item = {...stats,hold:3,pending:0,missing:[],hits:[trade]}
  const history = {
    start:'2024-01-02',end:'2025-01-06',days:245,folds:[],
    results:[false,true].map(stress=>({...stats,strategy:'增强模型前三',stress,win:42,annual:stress?-12:-6,
      drawdown:-20,total:-7,remaining:0,reached:false}))
  }
  const recent = {...history,days:20,results:history.results.map(g=>({...g,closed:0,win:null,annual:null,total:0}))}
  const current = {day:'2025-01-06',train:100,last_label:'2025-01-03',observations:[]}
  const report:FullReport = {
    samples:200,features:[],periods:[{hold:1,history,recent,current}],
    exploration:{hold:5,history,recent,current:{...current,positives:2}},
    events:{history:[item,{...item,hold:5,hits:[{...trade,net:90}]}],recent:[{...item,closed:0,hits:[],between:0}]}
  }
  const view=mount(FullModelReport,{props:{report}})
  expect(view.find('[aria-label="单笔净收益分布"]').exists()).toBe(false)
  await view.get('[aria-label="全候选分析"] button:last-child').trigger('click')
  expect(view.find('[aria-label="全候选组合对照"]').exists()).toBe(false)
  expect(view.get('[aria-label="单笔达标明细"] tbody tr').text()).toContain('90.00%')
  expect(view.get('[aria-label="单笔净收益分布"]').text()).toContain('1.000%')
  await view.get('[aria-label="全候选分析"] button:first-child').trigger('click')
  await view.get('[aria-label="组合费用"] button:last-child').trigger('click')
  expect(view.get('.focus').text()).toContain('-12.00%')
  await view.get('[aria-label="验证区间"] button:last-child').trigger('click')
  expect(view.get('.focus').text()).toContain('未年化')
  expect(view.get('.focus').text()).toContain('胜率 —')
  await view.get('[aria-label="全候选分析"] button:last-child').trigger('click')
  expect(view.find('[aria-label="单笔达标明细"]').exists()).toBe(false)
  await view.get('[aria-label="全候选分析"] button:first-child').trigger('click')
  await view.get('[aria-label="计划持有期"] button:last-child').trigger('click')
  expect(view.get('.warning').text()).toContain('净收益至少 40%')
  expect(view.text()).toContain('正样本 2 条')
  view.unmount()
})
