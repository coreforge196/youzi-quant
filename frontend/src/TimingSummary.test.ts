// @vitest-environment jsdom
/** 验证同一日的指标、模型来源和历史标记互相独立。 */
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import FactorAttribution from '@/FactorAttribution.vue'
import { eventLabel, summary } from '@/timing'
import type { TimingEvent } from '@/useOutlook'
import MarketChart from '@/MarketChart.vue'
import QuoteView from '@/QuoteView.vue'

const day = '2026-12-18'
const timing = {
  model:'趋势回踩', status:'等待条件', reason:'等待回踩',
  events:[
    {day:'2026-12-15',kind:'signal',model:'平台突破',price:5,reason:'量能达标'},
    {day:'2026-12-16',kind:'buy',model:'平台突破',price:5.01,reason:'开盘核验',signal:'2026-12-15'},
    {day:'2026-12-17',kind:'sell',model:'平台突破',price:4.80,reason:'止损',trigger:'2026-12-16'}
  ]
}
const portfolio = {model:'逆势补位',status:'当日策略空仓',reason:'单仓回测',events:[]}
const technical = {length:42,macd:-.02,k:48,d:47,j:50,rsi6:56.32,rsi12:52,rsi24:49}
afterEach(()=>vi.unstubAllGlobals())

test('保留未达标亏损并将它和模拟买卖分开统计',()=>{
  const proof = {passed:false,count:20,win:40,average:-.26}
  const watch:TimingEvent = {day,kind:'sell',net:-4.859,reason:'止损',proof}
  const trade:TimingEvent = {day,kind:'sell',net:-1.23,reason:'到期'}
  expect(eventLabel(watch)).toBe('出')
  expect(eventLabel(trade)).toBe('卖')
  expect(summary([trade,watch],true)).toBe('观察平仓 1 笔 · 0 盈 1 亏 · 平均净收益 -4.86%')
  expect(summary([trade,watch],false)).toBe('模拟平仓 1 笔 · 0 盈 1 亏 · 平均净收益 -1.23%')
})

test('默认显示正式排名的事件，技术观察需明确切换，切换股票清除上一股', async()=>{
  vi.stubGlobal('fetch',vi.fn(async (url:string)=>Response.json({
    day,close:5,technical,timing:url.includes('600002')?{...timing,events:[]}:timing,portfolio
  })))
  const view=mount(QuoteView,{props:{code:'600001',day,tab:'entry'},global:{stubs:{MarketChart:true}}})
  await flushPromises()
  expect(view.get('.timing').text()).toContain('当日策略空仓')
  expect(view.get('.timing').text()).not.toContain('趋势回踩')
  view.getComponent(MarketChart).vm.$emit('update:source','timing')
  await flushPromises()
  expect(view.get('.timing').text()).toContain('量能达标')
  expect(view.get('.timing').text()).toContain('5.01 元')
  expect(view.get('.timing').text()).toContain('止损（2026-12-16 触发）')
  const chart=view.getComponent(MarketChart)
  expect(chart.props('timing')).toEqual(timing)
  chart.vm.$emit('update:source','portfolio')
  await flushPromises()
  expect(chart.props('timing')).toEqual(portfolio)
  expect(view.get('.timing').text()).not.toContain('5.01 元')
  chart.vm.$emit('update:source','timing')
  await flushPromises()
  await view.setProps({code:'600002'})
  await flushPromises()
  expect(view.get('.timing').text()).toContain('逆势补位')
  expect(view.get('.timing').text()).not.toContain('止损（2026-12-16 触发）')
  view.unmount()
})

test('缩量回踩在没有突破时也可查看，历史观察不生成模拟成交',async()=>{
  const breakout = {...timing,events:[]}
  const coils = [{day:'2026-12-04',ratio:0.911,draw:0.0296,active:2,high:4.39}]
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({day,close:5,timing,portfolio,breakout,coils})))
  const view=mount(QuoteView,{props:{code:'002467',day,tab:'entry'},global:{stubs:{MarketChart:true}}})
  await flushPromises()
  expect(view.find('.coil-note').exists()).toBe(false)
  view.getComponent(MarketChart).vm.$emit('update:source','timing')
  await flushPromises()
  expect(view.get('.coil-note').text()).toContain('历史观察 · 2026-12-04')
  expect(view.get('.coil-note').text()).toContain('回落 2.96%')
  expect(view.get('.coil-note').text()).toContain('0.91 倍')
  await view.get('.coil-note button').trigger('click')
  const chart=view.getComponent(MarketChart)
  expect(chart.props('coils')).toEqual(coils)
  expect(chart.props('timing')).toEqual(breakout)
  expect(view.get('.coil-note').text()).toContain('12-04')
  chart.vm.$emit('update:source','portfolio')
  await flushPromises()
  expect(view.find('.coil-note').exists()).toBe(false)
  view.unmount()
})

test('突破复盘独立显示模拟买卖和退出触发日，切换后不污染原信号',async()=>{
  const breakout = {...timing,model:'放量突破复盘',proof:{passed:false,count:12,average:3,win:65},events:timing.events.map(e=>({
    ...e,proof:{passed:false,count:10,average:-1,win:40}
  }))}
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({day,close:5,timing,portfolio,breakout})))
  const view=mount(QuoteView,{props:{code:'002467',day,tab:'entry'},global:{stubs:{MarketChart:true}}})
  await flushPromises()
  view.getComponent(MarketChart).vm.$emit('update:source','timing')
  await flushPromises()
  await view.get('.breakout-link').trigger('click')
  const chart=view.getComponent(MarketChart)
  expect(chart.props('timing')).toEqual(breakout)
  expect(view.get('.proof').text()).toContain('2026-12-15 确认前')
  expect(view.get('.proof').text()).toContain('平均净收益 -1.00%')
  expect(view.get('.timing').text()).toContain('模拟买入')
  expect(view.get('.timing').text()).toContain('模拟卖出')
  expect(view.get('.timing').text()).toContain('2026-12-16 触发')
  expect(view.get('.timing').text()).toContain('不会向模拟账户下单')
  chart.vm.$emit('update:source','timing')
  await flushPromises()
  expect(chart.props('timing')).toEqual(timing)
  view.unmount()
})

test('模型无输入时展示带标记的行情值，不改真实输入和评分',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({day,close:5,technical})))
  const factors = [
    {name:'MACD 柱 / 收盘价',unit:'%',value:null,contribution:.02},
    {name:'KDJ · K',unit:'',value:42,contribution:-.01}
  ]
  const view=mount(FactorAttribution,{props:{day,row:{code:'600001',score:.01,attribution:{base:0,factors}}}})
  await flushPromises()
  expect(view.get('.readings').text()).toContain('56.32')
  expect(view.get('tbody').text()).toContain('-0.4%（参考）')
  expect(view.get('tbody').text()).toContain('42')
  expect(view.get('.raise').text()).toContain('+0.02000')
  expect(factors[0].value).toBeNull()
  view.unmount()
})
