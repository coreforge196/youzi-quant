// @vitest-environment jsdom
/** 只用隔离响应验证题材页面，禁止实际采集新闻或请求模型。 */
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import MarketEvents from '@/MarketEvents.vue'

const stamp = '2026-12-17T14:00:00+08:00'
const source = {
  title:'汽车进口限制', link:'https://example.org/a', published:stamp, first_seen:stamp,
  channel:'财经', source:'测试来源', evidence:'媒体报道', topics:['汽车产业'], matches:{汽车产业:'汽车'},
  basis:'标题', tone:'风险提示', status:'计划或预期'
}
const feed = {
  as_of:stamp, checked:stamp, enabled:true, raw_count:2, sources:[], calendar:[],
  rows:[{ ...source, latest:stamp, reports:2, others:[{...source,link:'https://example.org/b',title:'相关报道'}] }],
  topics:{汽车产业:['汽车']}
}
const fetcher = vi.fn(async (path:string, options:RequestInit) => {
  if (path.endsWith('study')) return Response.json({report:{day:'2026-12-16',observed:'过往样本'}})
  if (path.endsWith('/sectors/latest')) return Response.json({
    days:['2026-12-15',options.method==='POST'?'2026-12-17':'2026-12-16'],
    latest:[{sector:'电力',hits:2,stocks:2,days:1}], updated:stamp, source:'intraday',warning:'',
    rows:[
      {sector:'电力',hits:4,stocks:2,days:2}, {sector:'汽车零部件',hits:8,stocks:5,days:2}
    ]
  })
  if (path.endsWith('briefing')) return Response.json(options.method==='POST' ?
    {model:'测试', as_of:stamp, ideas:[{...source,topic:'汽车产业',rationale:'证据有限',confirm:'需要核验',avoid:'未确认'}]} :
    {configured:true, model:'测试', reasoning_effort:'high'})
  return Response.json(options.method==='POST' ? {...feed,added:1} : feed)
})

beforeEach(() => {
  vi.stubGlobal('fetch',fetcher)
  history.replaceState(null,'','#events')
})
afterEach(() => {
  vi.unstubAllGlobals()
  fetcher.mockClear()
  history.replaceState(null,'','#events')
})

test('无需选股归档即可切换最新交易日并独立刷新，轮询失败保留表格',async () => {
  vi.useFakeTimers()
  const view = mount(MarketEvents)
  try {
    await flushPromises()
    expect(view.text()).toContain('盘中快照')
    await view.get('[aria-label="涨停统计范围"] button').trigger('click')
    expect(view.get('tbody').text()).toContain('电力')
    expect(view.get('tbody').text()).not.toContain('汽车零部件')
    await view.get('[aria-label="刷新涨停池"]').trigger('click')
    await flushPromises()
    expect(view.text()).toContain('2026-12-17')
    expect(fetcher.mock.calls.filter(([,opt])=>opt.method==='POST').map(([p])=>p)).toEqual(['/api/v1/sectors/latest'])
    fetcher.mockRejectedValueOnce(new Error('临时断网'))
    await vi.advanceTimersByTimeAsync(60000)
    await flushPromises()
    expect(view.text()).toContain('保留上次结果')
    expect(view.get('tbody').text()).toContain('电力')
    expect(fetcher.mock.calls.filter(([p])=>p.endsWith('sectors/latest'))).toHaveLength(3)
  } finally {
    view.unmount()
    vi.useRealTimers()
  }
})

async function navigate(hash:string) {
  history.replaceState(null,'',hash)
  window.dispatchEvent(new HashChangeEvent('hashchange'))
  await flushPromises()
}

test('行业热度独立显示涨停池日期并仅关联同日排名，切换和后退只显示一层当前视图',async () => {
  const official={day:'2026-12-16',items:[{code:'600002',name:'正式测试',industry:'汽车零部件',score:.05,price:8,rank:1,reason:'行业补位',change:.01}]}
  const view = mount(MarketEvents,{props:{official}})
  await flushPromises()
  const current = () => view.get('nav [aria-current="page"]').text()
  expect(current()).toBe('行业热度')
  expect(view.findAll('nav a').map(a=>a.attributes('href'))).toEqual(['#events','#events?tab=news','#events?tab=ai'])
  expect(view.text()).toContain('2026-12-15 至 2026-12-16')
  expect(view.text()).not.toContain('立即采集')
  expect(view.get('tbody tr').text()).toContain('汽车零部件')
  expect(view.get('tbody a').attributes('href')).toBe('#quotes?code=600002&day=2026-12-16')
  expect(view.get('tbody').text()).not.toContain('测试股票')
  await view.setProps({official:{...official,day:'2026-12-18'}})
  expect(view.find('tbody a').exists()).toBe(false)
  await navigate('#events?tab=news')
  expect(current()).toBe('新闻事件')
  expect(view.find('[aria-label="历史涨停池"]').exists()).toBe(false)
  await navigate('#events?tab=ai')
  expect(current()).toBe('AI 观察计划')
  expect(view.text()).toContain('可能产生费用')
  expect(view.text()).not.toContain('立即采集')
  await navigate('#events')
  expect(current()).toBe('行业热度')
  expect(fetcher.mock.calls.every(([,options])=>!options.method)).toBe(true)
  view.unmount()
})

test('新闻链接展示去重题材和风险，旧行情不混入，点击风险查看全部来源',async () => {
  await navigate('#events?tab=news')
  const view = mount(MarketEvents)
  await flushPromises()
  expect(view.text()).toContain('合并后 1 件')
  expect(view.text()).not.toContain('过往样本')
  expect(view.text()).not.toContain('样本均涨幅')
  await view.get('button.risk').trigger('click')
  await navigate(location.hash)
  expect(view.text()).toContain('标题含「汽车」')
  expect(view.text()).toContain('相关报道')
  expect((view.get('select[aria-label="消息筛选"]').element as HTMLSelectElement).value).toBe('风险')
  expect(view.get('a[href^="#events?topic="]').text()).toBe('查关联行业')
  expect(fetcher).toHaveBeenCalledTimes(2)
  await view.get('button.primary').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('本次新增 1 条')
  expect(fetcher.mock.calls.filter(([,options])=>options.method==='POST').map(([path])=>path)).toEqual(['/api/v1/events'])
  view.unmount()
})

test('重载 AI 标签只读配置，明确点击后才生成并显示核对条件',async () => {
  await navigate('#events?tab=ai')
  const view = mount(MarketEvents)
  await flushPromises()
  expect(view.text()).toContain('推理强度 高')
  expect(fetcher.mock.calls).toEqual([['/api/v1/briefing',{}]])
  await view.get('button.primary').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('需要核验')
  expect(view.text()).toContain('未确认')
  expect(fetcher.mock.calls.filter(([,options])=>options.method==='POST').map(([path])=>path)).toEqual(['/api/v1/briefing'])
  view.unmount()
})
