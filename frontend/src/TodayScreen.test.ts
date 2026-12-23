// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import TodayScreen from '@/TodayScreen.vue'
import { selectedStrategy } from '@/strategy'

test('启动前只列出有效未突破样本，确认列表独立展示', async()=>{
  const result={scan_id:1,day:'2026-12-17',session:1,observed:'2026-12-17 10:03:00',band:[1,10],valid:3,total:3,
    rows:[{code:'600001',name:'临近',state:'待确认',prelaunch:true},{code:'600002',name:'已突破',state:'模拟触发'},
      {code:'600003',name:'过期',state:'需刷新',prelaunch:true}].map(row=>({...row,price:8,change:1,peak:2}))}
  vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>result})))
  const view=mount(TodayScreen,{props:{strategy:'breakout',running:false,status:{latest:null,jobs:[]}},
    global:{stubs:{MarketChart:true}}})
  await flushPromises()
  expect(view.get('tbody').text()).toContain('临近')
  expect(view.get('tbody').text()).not.toMatch(/已突破|过期/)
  expect(view.find('.preview-buy').exists()).toBe(false)
  await view.findAll('.stage button')[1].trigger('click')
  expect(view.get('tbody').text()).toContain('已突破')
  expect(view.find('.preview-buy').exists()).toBe(true)
  view.unmount()
})

test('观察名单按实际数量展示，同行业同距离先看缩量更多的，支持搜索全部', async()=>{
  const rows = [8.5,8.2,8.1,8.1].map((floor,i)=>({
    floor, price:8, change:0, peak:1, time:'10:02:59', ratio:0.8-i/10, pressure:floor-0.01, support:7.9, peak_limit:8.6,
    name:'标的'+i, code:'60000'+i, prelaunch:true, state:'待确认', score:90-i
  }))
  const result={scan_id:1,day:'2026-12-17',session:1,observed:'2026-12-17 10:03:00',band:[1,10],rows}
  vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>result})))
  const view=mount(TodayScreen,{props:{strategy:'breakout',running:false,status:{latest:null,jobs:[]}},
    global:{stubs:{MarketChart:true}}})
  await flushPromises()
  expect(view.findAll('tbody .name').map(b=>b.text().slice(0,3))).toEqual(['标的3','标的2','标的1','标的0'])
  expect(view.get('.decision').text()).toContain('8.10 元')
  expect(view.get('tbody').text()).toContain('1.25%')
  expect(view.get('.ranking button[aria-pressed=true]').text()).toContain('研究观察')
  await view.get('[aria-label="搜索今日候选"]').setValue('600002')
  expect(view.get('.decision').text()).toContain('标的2')
  view.unmount()
})

afterEach(()=>{vi.unstubAllGlobals();vi.useRealTimers()})

test('午休回看不清空名单，午后跨时段报价不误报休市',async()=>{
  const sample={scan_id:1,session:0,clock:'11:52:00',day:'2026-12-18',observed:'2026-12-18 11:31:00',band:[1,15],
    rows:[{code:'600719',name:'大连热电',state:'仅回看',price:7.45,change:0,peak:1,score:null,prelaunch:true,time:'11:30:00'}]}
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json(sample)))
  const view=mount(TodayScreen,{props:{strategy:'breakout',running:false,status:{latest:null,jobs:[]}},
    global:{stubs:{MarketChart:true,MinuteChart:true}}})
  await flushPromises()
  expect(view.text()).toContain('午间休市')
  expect(view.get('tbody').text()).toContain('大连热电')
  expect(view.find('.preview-buy').exists()).toBe(false)
  sample.session=2
  sample.clock='13:00:05'
  await view.findAll('.stage button')[2].trigger('click')
  await view.setProps({status:{latest:null,jobs:[],plan:{min_fen:100,max_fen:1500,capital:40000}}})
  await flushPromises()
  expect(view.text()).not.toMatch(/非当前交易时段|午间休市/)
  expect(view.text()).toContain('立即重新扫描')
  view.unmount()
})

test('日常选股固定量价择强，其他策略仅由工具页或明确的旧书签打开', () => {
  for (const hash of ['', '#screener', '#screener?strategy=unknown', '#screener?strategy=flow']) {
    expect(selectedStrategy(hash)).toBe('flow')
  }
  expect(selectedStrategy('#tools')).toBe('stages')
  expect(selectedStrategy('#filters')).toBe('custom')
  for (const key of ['momentum','quiet','breakout','close','active','burst','volume','stages','custom','rebound']) {
    expect(selectedStrategy('#screener?strategy=' + key)).toBe(key)
  }
})

test('报价超时撤下模拟触发，只允许触发扫描任务',async()=>{
  vi.useFakeTimers()
  const result={scan_id:1,session:1,day:'2026-12-17',observed:'2026-12-17 10:03:00',band:[1,15],valid:1,total:1,
    rows:[{code:'600001',name:'测试',price:10,change:1,peak:1,time:'10:02:30',state:'模拟触发',valid_for:2}]}
  vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>result})))
  const view=mount(TodayScreen,{props:{strategy:'momentum',running:false,status:{latest:null,jobs:[]}},
    global:{stubs:{MinuteChart:true,MarketChart:true}}})
  await flushPromises()
  expect(view.get('tbody').text()).toContain('模拟触发')
  await vi.advanceTimersByTimeAsync(3000)
  expect(view.get('tbody').text()).not.toContain('测试')
  await view.findAll('.ranking button')[1].trigger('click')
  expect(view.get('tbody').text()).toContain('需刷新')
  expect(view.get('.hint').text()).toContain('立即重新扫描')
  await view.get('.primary').trigger('click')
  expect(view.emitted('scan')).toHaveLength(1)
  view.unmount()
})
