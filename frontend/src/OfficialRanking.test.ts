// @vitest-environment jsdom
/** 测试构造的排名仅验证展示与异常保护。 */
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import OfficialRanking from '@/OfficialRanking.vue'

const status={latest:null,jobs:[]}
const first={rank:1,code:'600001',name:'测试甲',price:6,score:.7,change:.01,reason:'正式首名'}
const next={...first,rank:2,code:'600002',name:'测试乙'}
const signal={model:'flow',strategy:'fill',day:'2026-12-18',eligible:2,ready:true,pick:first,accounts:[],ranking:[first,next]}
afterEach(()=>vi.unstubAllGlobals())

test('其他页面共用首名及信号日，刷新遇到排位重复或首名冲突立即撤下旧名单',async()=>{
  vi.stubGlobal('fetch',vi.fn()
    .mockResolvedValueOnce(Response.json(signal))
    .mockResolvedValueOnce(Response.json({...signal,ranking:[first,first]}))
    .mockResolvedValueOnce(Response.json({...signal,pick:next})))
  const view=mount(OfficialRanking,{props:{status}})
  await flushPromises()
  expect(view.get('a[href^="#quotes"]').attributes('href')).toBe('#quotes?code=600001&day=2026-12-18')
  await view.get('button[aria-expanded]').trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(2)
  for(let i=0;i<2;i++){
    await view.get('.reload').trigger('click')
    await flushPromises()
    expect(view.text()).toContain('不一致')
    expect(view.text()).not.toContain('测试甲')
    expect(view.find('tbody').exists()).toBe(false)
  }
  view.unmount()
})

test('每日推荐可以查看全部，不能显示首名核验，重复排名会被拦截',async()=>{
  const daily={...signal,candidates:2,eligible:0,pick:null,ranking:[],daily:[first,next]}
  vi.stubGlobal('fetch',vi.fn()
    .mockResolvedValueOnce(Response.json(daily))
    .mockResolvedValueOnce(Response.json({...daily,daily:[first,first]})))
  const view=mount(OfficialRanking,{props:{status}})
  await flushPromises()
  await view.get('button[aria-expanded]').trigger('click')
  expect(view.text()).toContain('仅观察 · 不自动买入')
  expect(view.text()).not.toContain('首名核验')
  expect(view.findAll('tbody tr')).toHaveLength(2)
  expect(view.emitted('ranking')?.at(-1)?.[0]).toMatchObject({daily:true,items:[first,next]})
  await view.get('.reload').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('不一致')
  expect(view.text()).not.toContain('测试甲')
  view.unmount()
})

test('兼容旧后端时排除仅观察，上市核验日不一致则拒绝更新',async()=>{
  const data={...signal,candidates:3,ranking:undefined}
  const pool={ready:true,day:data.day,omitted:0,items:[{...next,state:'eligible'},{...first,state:'eligible'},{code:'600003',state:'watch'}]}
  vi.stubGlobal('fetch',vi.fn((url:string)=>Promise.resolve(Response.json(url.endsWith('candidates')?pool:data))))
  const view=mount(OfficialRanking,{props:{status}})
  await flushPromises()
  await view.get('button[aria-expanded]').trigger('click')
  expect(view.get('tbody tr').text()).toContain('测试甲')
  expect(view.text()).not.toContain('600003')
  pool.day='2026-12-17'
  await view.get('.reload').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('未同步')
  view.unmount()
})
