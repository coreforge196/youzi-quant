// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import OutlookPanel from '@/OutlookPanel.vue'

afterEach(()=>vi.unstubAllGlobals())

async function panel(pause = '', samples = 25, held?:number) {
  const props = {code:'600001', day:'2026-12-16', held}
  const rates = samples<20 ? [] : [1,2,3].map(days=>({days,hits:days*2,percent:8*days,baseline:12}))
  const entry = {trigger:10.11,invalid:9.8,gap:1.1,pause,rates}
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({
    entry,samples,day:props.day,close:10,support:9.8,first:'2025-01-01',control:60,excluded:0,horizons:[]
  })))
  const view=mount(OutlookPanel,{props})
  await flushPromises()
  return view
}

test('买点预判列出短线条件和三个累计确认比例，不直接下单',async()=>{
  const view=await panel()
  const area=view.get('[aria-label="短线买点预判"]')
  expect(area.text()).toContain('10.11 元')
  expect(area.text()).toContain('9.80 元')
  expect(area.text()).toContain('1.10%')
  expect(area.text()).toContain('下一交易日确认')
  expect(area.text()).toContain('3 日内确认')
  expect(area.text()).toContain('24.0% · 6/25 次')
  expect(area.findAll('button')).toHaveLength(0)
  view.unmount()
})

test('转弱隐藏观察价，样本不足隐藏概率',async()=>{
  const paused=await panel('已出现转弱信号')
  expect(paused.text()).toContain('暂缓观察')
  expect(paused.text()).not.toContain('10.11 元')
  paused.unmount()
  const sparse=await panel('',19)
  expect(sparse.text()).toContain('暂不估计确认比例')
  sparse.unmount()
})

test('强势行情缺少可比样本，仍能核对已到期的实际变化',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({
    day:'2026-12-17',close:7.45,support:5.6,first:'2020-10-15',horizons:[],
    insufficient:[{days:1,samples:4,spaced:3}],
    reviews:[{days:1,start:'2026-12-16',end:'2026-12-17',close:7.74,actual:-3.74677,median:null,error:null}]
  })))
  const view=mount(OutlookPanel,{props:{code:'600719',day:'2026-12-17'}})
  await flushPromises()
  expect(view.text()).toContain('仅 4 个相似样本')
  expect(view.find('[aria-label="未来走势估计"]').exists()).toBe(false)
  const reviews=view.get('[aria-label="已到期走势复核"]')
  expect(reviews.text()).toContain('-3.75%')
  expect(reviews.text()).toContain('样本不足')
  view.unmount()
})

test('已有持仓只复核退出，第三日到期',async()=>{
  const view=await panel('',25,1)
  expect(view.text()).not.toContain('买点预判')
  expect(view.text()).toContain('第 2 日复核')
  await view.setProps({held:3})
  expect(view.text()).toContain('短线观察期结束')
  view.unmount()
})
