// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import StudyDesk from '@/StudyDesk.vue'

afterEach(()=>{
  vi.unstubAllGlobals()
  history.replaceState(null, '', location.pathname)
})

test('模型训练报告可直接打开，不请求盘中扫描或触发训练',async()=>{
  history.replaceState(null, '', '#study?model')
  const fetcher = vi.fn(async()=>Response.json({report:null, observations:[]}))
  vi.stubGlobal('fetch', fetcher)
  const view = mount(StudyDesk,{ props:{status:{jobs:[],latest:null}} })
  try {
    await flushPromises()
    expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/v1/study/model', {})
    expect(view.get('a[href="#study"]').text()).toContain('返回')
    expect(view.find('[aria-label="复盘轮次"]').exists()).toBe(false)
  } finally { view.unmount() }
})

test('复盘查看样本、未结清统计和手动模型入口，切换旧轮次清掉结果',async()=>{
  const sample={code:'000001',name:'测试股票',price:10,sector:'软件',time:'10:05:00',active:true,change:2}
  const group={name:'测试题材',count:1,up:1,share:1,mean:2,active:1,codes:[sample.code]}
  const data={days:['2026-12-17'],rounds:[{id:1,observed:'2026-12-17 10:00:00'}],
    report:{id:2,valid:1,shapes:[],failures:[],facts:[{text:'覆盖情况'},{text:'形态情况'}],
      trial:{capital:4000000,groups:[]},market:{topics:[group],sectors:[],covered:1,samples:{[sample.code]:sample}}}}
  const fetcher=vi.fn(async(path:string)=>({ok:true,json:async()=>{
    if(path.endsWith('performance')) return [{name:'对照组',mean:null,win_rate:null,payoff:null}]
    if(path.endsWith('briefing')) return {model:'测试模型',focus:[{index:0,check:'样本覆盖',action:'核实资料'}]}
    if(path.includes('scan_id')) return {...data,report:null}
    return data
  }}))
  vi.stubGlobal('fetch',fetcher)
  const view=mount(StudyDesk,{props:{status:{jobs:[],latest:null}}})
  await flushPromises()
  expect(view.get('a[href="#study?model"]').text()).toContain('模型训练与验证')
  await view.get('tbody button').trigger('click')
  expect(view.get('[aria-label="成分样本"]').text()).toContain('测试股票')
  await view.findAll('.tabs button')[3].trigger('click')
  await view.get('.history button').trigger('click')
  await flushPromises()
  expect(view.get('[aria-label="跨日统计"]').text()).toContain('—')
  await view.findAll('.tabs button')[4].trigger('click')
  expect(fetcher).toHaveBeenCalledTimes(2)
  await view.get('.ai button').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('核实资料')
  await view.get('[aria-label="复盘轮次"]').setValue('1')
  await flushPromises()
  expect(view.text()).not.toContain('测试模型')
  expect(view.text()).toContain('没有策略复盘记录')
  view.unmount()
  history.replaceState(null, '', '#study?paper')
  const trial = mount(StudyDesk,{props:{status:{jobs:[],latest:null}}})
  try {
    await flushPromises()
    expect(trial.get('.tabs [aria-pressed="true"]').text()).toBe('盘中回放')
    expect(trial.find('.history button').exists()).toBe(true)
  } finally { trial.unmount() }
})
