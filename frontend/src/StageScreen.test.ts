// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import StageScreen from '@/StageScreen.vue'
import type { Status } from '@/market'

const status:Status={jobs:[],latest:null}
const day='2026-12-17'
const row={code:'600001',name:'测试甲',price:10,change:1,time:'15:00:00',trigger:10.01,support:9.8,ratio:0.7}
const other={...row,code:'600002',name:'测试乙'}
const preview={observed:day+' 15:05:23',prior:'2026-12-16',total:2,valid:2,watch:[row],pullbacks:[]}
const recheck={...preview,observed:day+' 15:30:15',watch:[other],pullbacks:[{...row,prev:10,avg:2}]}

afterEach(()=>{
  vi.unstubAllGlobals()
  location.hash=''
})

test('复核按阶段和策略对照，强势回调快照不显示模拟下单',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({day,today:day,clock:'15:35',band:[1,15],results:{preview,recheck}})))
  const view=mount(StageScreen,{props:{status,records:[]}})
  await flushPromises()
  expect(view.text()).toContain('较初选新增 1 只，移出 1 只')
  expect(view.text()).toContain('测试乙')
  expect(view.get('a[href="#logs?kind=recheck"]').text()).toBe('执行日志')
  await view.findAll('.periods button')[1].trigger('click')
  expect(view.text()).toContain('测试甲')
  expect(view.text()).toContain('2.00 亿')
  expect(view.text()).not.toContain('测试乙')
  expect(view.find('a[href="#paper"]').exists()).toBe(false)
  await view.findAll('.steps button')[2].trigger('click')
  expect(view.text()).toContain('15:05:23')
  view.unmount()
})

test('错过初选时保留空状态，不能显示复核结果冒充初选',async()=>{
  location.hash='#screener?strategy=stages&stage=preview'
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({day,today:day,clock:'16:00',band:[1,15],results:{recheck}})))
  const view=mount(StageScreen,{props:{status,records:[]}})
  await flushPromises()
  expect(view.text()).toContain('错过时段')
  expect(view.text()).not.toContain('测试乙')
  view.unmount()
})
