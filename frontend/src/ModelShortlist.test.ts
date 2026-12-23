// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import ModelShortlist from '@/ModelShortlist.vue'

test('只展示选中模型，切换费用保留选择，社区变体单独核对', async()=>{
  const results=[true,false].flatMap(stress=>['2017','2024'].map(start=>({
    key:'probe_size',strategy:'观察模型',source:'probe' as const,mode:'size' as const,start,end:'2026',
    total:stress?4:6,win:56,annual:1,profit:100,closed:80,drawdown:-5,stress,
    year_return:-.54,without_five:-895.02,extended:0,reduced:80,enlarged:0,floor:0,goal:0,hit_rate:null,
  })))
  const other=results.map(r=>({...r,key:'public_fixed',source:'public' as const,strategy:'公开条件'}))
  const report={end:'2026',cutoff:'2025',weeks:19,total:12,quarters:3,chosen:['probe_size'],results:[...results,...other],launch:[]}
  const view=mount(ModelShortlist,{props:{report}})
  expect(view.findAll('article')).toHaveLength(1)
  expect(view.get('.risk').text()).toContain('-0.54%')
  expect(view.get('.risk').text()).toContain('-895.02')
  expect(view.get('article').text()).toContain('+6.00%')
  const click=(label:string)=>view.findAll('button').find(b=>b.text()===label)!.trigger('click')
  await click('压力费用')
  expect(view.get('article').text()).toContain('+4.00%')
  await click('同花顺条件对照')
  expect(view.get('tbody').text()).toContain('公开条件')
  expect(view.get('tbody').text()).not.toContain('观察模型')
  await view.setProps({report:{...report,chosen:[]}})
  expect(view.findAll('article')).toHaveLength(0)
  view.unmount()
})
