// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import MarketChart from '@/MarketChart.vue'
import DailyHistory from '@/DailyHistory.vue'
import type { OfficialList } from '@/flow'

const day='2026-12-16'
const official:OfficialList={
  day, items:['600001','600002'].map((code,i)=>({
    code, name:'样本'+i, rank:i+1, price:10, change:0, score:1-i, reason:'入选'
  }))
}
function mountDesk(){
  vi.stubGlobal('fetch',vi.fn(async (path:string)=>{
    if (path.endsWith('coverage')) return Response.json({
      full:true,first:'2020-01-01',last:day,sessions:[{day,ready:true}]
    })
    const limited=path.includes('600002')
    return Response.json({
      day,first:'2025-01-01',support:9,close:10,previous:9.9,samples:25,control:40,excluded:0,horizons:[],
      adjusted:['2026-11-27'],
      indicators:limited ? null : {k:64,d:59,j:74,j_delta:3.8,dif:0.024,dea:0.032,macd:-0.016,macd_delta:-0.0026},
      entry:{pause:limited?'前期涨幅已超限':'',trigger:10.01,gap:.1,invalid:9.8,
        rates:[{days:1,percent:20,hits:5,baseline:10}]}
    })
  }))
  return mount(DailyHistory,{attachTo:document.body,props:{running:false,official},global:{stubs:{MarketChart:true}}})
}
afterEach(()=>{vi.unstubAllGlobals();sessionStorage.clear();history.replaceState(null,'','#quotes')})

test('正式入选需明确选择，切换清除成本，日线数据与分析分开且不丢失股票',async()=>{
  const view=mountDesk()
  await flushPromises()
  expect(view.find('.identity').exists()).toBe(false)
  await view.get('.browse button:nth-child(2)').trigger('click')
  await flushPromises()
  expect(view.get('.identity').text()).toContain('样本0')
  expect(view.get('.maintenance').isVisible()).toBe(false)
  expect(view.get('progress').attributes('value')).toBe('20')
  await view.get('.basis input').setValue('8')
  await view.get('form').trigger('submit')
  expect(location.hash).toContain('tab=holding')
  await view.setProps({hash: location.hash})
  expect(view.text()).toContain('+25.00%')
  await view.get('[aria-label="下一只入选股"]').trigger('click')
  await flushPromises()
  expect(view.get('.identity').text()).toContain('样本1')
  expect(view.text()).not.toContain('+25.00%')
  expect(view.text()).toContain('2026-11-27 除权')
  await view.setProps({hash:'#quotes?code=600002&day='+day})
  expect(view.find('.prices').exists()).toBe(false)
  expect(view.text()).toContain('前期涨幅已超限')
  await view.setProps({hash:view.get('a[href*="tab=data"]').attributes('href')})
  expect(view.get('.maintenance').isVisible()).toBe(true)
  await view.get('.maintenance .primary').trigger('click')
  expect(view.emitted('update')).toHaveLength(1)
  await view.setProps({hash:'#quotes?code=600002&day='+day})
  await flushPromises()
  expect(view.get('.identity').text()).toContain('样本1')
  view.unmount()
})

test('日内快照改变现价时指标仍取已核验收盘，切股撤下缺失值',async()=>{
  const view=mountDesk()
  await flushPromises()
  await view.setProps({hash:'#quotes?code=600001&day='+day+'&tab=technical'})
  await flushPromises()
  const region='[aria-label="技术指标"]'
  expect(view.get(region).text()).toContain(day+' 收盘')
  expect(view.get(region).text()).toContain('+3.80')
  expect(view.get(region).text()).toContain('-0.0160')
  expect(view.get(region).text()).toContain('-0.0026')
  view.getComponent(MarketChart).vm.$emit('snapshot',{
    state:'snapshot',code:'600001',prior:day,previous:10,source:'测试',
    time:'10:11:12',change:3,bar:['2026-12-17',10.3,10,10.5,9.8,300,31]
  })
  await flushPromises()
  expect(view.get('.identity').text()).toContain('2026-12-17')
  expect(view.get(region).text()).toContain(day+' 收盘')
  await view.get('[aria-label="下一只入选股"]').trigger('click')
  await flushPromises()
  expect(view.get(region).text()).toContain('不足 60 根')
  expect(view.get(region).text()).not.toContain('-0.0160')
  view.unmount()
})

test('直接打开日线数据页后返回分析时保留股票和信号日，维护页不加载图表', async () => {
  sessionStorage.setItem('quote-last', '600001')
  const link = '#quotes?code=600002&day=2026-12-14'
  history.replaceState(null, '', link + '&tab=data')
  const view = mountDesk()
  await flushPromises()
  expect(view.findComponent(MarketChart).exists()).toBe(false)
  expect(view.get('[aria-label="个股行情视图"] a').attributes('href')).toBe(link)
  await view.setProps({ hash: link })
  await flushPromises()
  expect(view.getComponent(MarketChart).props('code')).toBe('600002')
  expect(view.getComponent(MarketChart).props('day')).toBe('2026-12-14')
  view.unmount()
})

test('恢复本标签上次查询，错误代码不提交',async()=>{
  sessionStorage.setItem('quote-last','600002')
  const view=mountDesk()
  await flushPromises()
  expect(view.get('.identity').text()).toContain('样本1')
  await view.get('.symbol input').setValue('12')
  await view.get('form').trigger('submit')
  expect(view.get('[role="alert"]').text()).toContain('六位股票代码')
  expect(fetch).toHaveBeenCalledTimes(2)
  view.unmount()
})

test('逆势补位链接优先打开该股票与信号日，不能被上次查询覆盖', async () => {
  sessionStorage.setItem('quote-last', '600001')
  location.hash = '#quotes?code=600002&day=2026-12-14'
  const view = mountDesk()
  try {
    await flushPromises()
    expect(view.get<HTMLInputElement>('.symbol input').element.value).toBe('600002')
    const chart = view.getComponent(MarketChart)
    expect(chart.props('code')).toBe('600002')
    expect(chart.props('day')).toBe('2026-12-14')
  } finally {
    view.unmount()
    location.hash = ''
  }
})
