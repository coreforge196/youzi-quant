// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import PaperDesk from '@/PaperDesk.vue'
import type { Status } from '@/market'

const day = '2026-12-16'
const next = '2026-12-17'
const status: Status = { latest: null, jobs: [], market_cutoff: day, market_cutoff_hour: 18 }
const wallet = { id: 1, day, start:day, capital: 1000000, equity: 1000000, version: 1, holdings: [] }
const ticket = { id: 1, day, state: 'pending', name: '测试', side: 'buy', limit: 697, shares: 1000 }

afterEach(() => {
  localStorage.clear()
  history.replaceState(null,'',location.pathname)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

test('模拟盘可跳转计划任务，删除被取消时不写入，删除后开户使用最新核验日', async () => {
  let exists = true
  const fetch = vi.fn(async (path:string, init?: RequestInit) => {
    if (path.endsWith('/paper')) return Response.json({ accounts: exists ? [wallet] : [], days: ['2026-12-11', day] })
    if (init?.method === 'DELETE') {
      expect(JSON.parse(String(init.body))).toEqual({version:1})
      exists = false
      return Response.json({deleted:true})
    }
    const fresh = {...wallet, orders:[], auto_buy:false, following:null}
    return Response.json(fresh)
  })
  vi.stubGlobal('fetch', fetch)
  const view = mount(PaperDesk, { props: {status, running:false} })
  await flushPromises()
  expect(view.get('.automation a').attributes('href')).toBe('#tasks')
  expect(view.find('.remove').exists()).toBe(false)
  await view.get('.account-tools [aria-haspopup=dialog]').trigger('click')
  expect(view.get('.manage').text()).toContain('新建账户')
  await view.get('.remove').trigger('click')
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(fetch.mock.calls.filter(([path])=>path.endsWith('/flow'))).toHaveLength(1)
  expect(view.findAll('dialog')).toHaveLength(1)
  await view.get('.confirm-box').trigger('cancel')
  await flushPromises()
  expect(view.get('dialog h2').text()).toBe('账户管理')
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(fetch.mock.calls.filter(([path])=>path.endsWith('/flow'))).toHaveLength(1)
  await view.get('.remove').trigger('click')
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  expect(exists).toBe(false)
  expect(localStorage.getItem('paper-wallet')).toBeNull()
  expect(view.find('dialog').exists()).toBe(false)
  expect(view.find('form select').exists()).toBe(false)
  expect(view.find('input[type=date]').exists()).toBe(false)
  expect(view.text()).toContain('最新核验日 '+day)
  expect(view.get('form .primary').attributes('disabled')).toBeUndefined()
  view.unmount()
})

test('账户管理不挤掉持仓和委托草稿，开户失败可重试，成功后切换至新账户', async () => {
  let attempts = 0
  const fetch = vi.fn(async (path:string, init?:RequestInit) => {
    if (init?.method === 'POST') {
      attempts++
      expect(path).toBe('/api/v1/paper')
      expect(JSON.parse(String(init.body))).toEqual({day, capital:35000})
      if (attempts === 1) return Response.json({detail:'最新核验日已变化'}, {status:409})
      return Response.json({...wallet,id:2,orders:[],capital:3500000,equity:3500000})
    }
    if (path.endsWith('/paper')) return Response.json({accounts:[wallet],days:[day]})
    return Response.json({...wallet,orders:[]})
  })
  vi.stubGlobal('fetch',fetch)
  history.replaceState(null, '', '#paper?account=1&tab=trades')
  const view = mount(PaperDesk,{props:{status,running:false}})
  await flushPromises()
  const manager = view.get('.account-tools [aria-haspopup=dialog]')
  await view.get('input[maxlength="6"]').setValue('600')
  await manager.trigger('click')
  expect(view.get('dialog h2').text()).toBe('账户管理')
  expect(view.get('.balances').text()).toContain('总资产')
  expect(view.get<HTMLInputElement>('dialog input').element.value).toBe('40000')
  await view.get('dialog input').setValue(1.5)
  expect(view.get('dialog .primary').attributes('disabled')).toBeDefined()
  await view.get('dialog form').trigger('submit')
  await view.get('dialog').trigger('cancel')
  expect(attempts).toBe(0)
  expect(view.find('dialog').exists()).toBe(false)
  expect(view.get<HTMLInputElement>('input[maxlength="6"]').element.value).toBe('600')
  expect(view.get('a[aria-current=page]').text()).toBe('成交')
  await manager.trigger('click')
  await view.get('dialog input').setValue(35000)
  await view.get('dialog form').trigger('submit')
  await flushPromises()
  expect(view.get('dialog [role=alert]').text()).toContain('最新核验日已变化')
  expect(view.get<HTMLInputElement>('dialog input').element.value).toBe('35000')
  expect(localStorage.getItem('paper-wallet')).toBe('1')
  await view.get('dialog form').trigger('submit')
  await flushPromises()
  expect(attempts).toBe(2)
  expect(view.find('dialog').exists()).toBe(false)
  expect(view.get('.balances').text()).toContain('35,000.00')
  expect(location.hash).toBe('#paper?account=2&tab=holdings')
  expect(localStorage.getItem('paper-wallet')).toBe('2')
  view.unmount()
})

test('撤单须核对账户与委托，取消不写入，确认时不操作已切换的账户', async () => {
  const order = {...ticket, code:'600001'}
  const fetch = vi.fn(async (path:string, init?:RequestInit) => {
    if (path.endsWith('/paper')) return Response.json({accounts:[wallet,{...wallet,id:2}],days:[day]})
    if (init?.method === 'POST') {
      return Response.json({...wallet, id:2, orders:[{...order,state:'cancelled'}]})
    }
    return Response.json({...wallet,id:path.endsWith('/2') ? 2 : 1, orders:[order]})
  })
  vi.stubGlobal('fetch',fetch)
  history.replaceState(null, '', '#paper?account=1&tab=orders')
  const view = mount(PaperDesk, {props:{status,running:false}})
  await flushPromises()
  await view.get('tbody button').trigger('click')
  expect(view.get('.confirm-box').text()).toContain('账户 1 · 测试 600001')
  expect(view.get('.confirm-box').text()).toContain('买入 1000 股')
  await view.get('.confirm-box .cancel').trigger('click')
  await view.get('tbody button').trigger('click')
  history.replaceState(null, '', '#paper?account=2&tab=orders')
  window.dispatchEvent(new HashChangeEvent('hashchange'))
  await flushPromises()
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  expect(view.get('[role=alert]').text()).toContain('账户已变化')
  expect(fetch.mock.calls.some(([,init])=>init?.method==='POST')).toBe(false)
  await view.get('tbody button').trigger('click')
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  expect(fetch.mock.calls.filter(([,init])=>init?.method==='POST').map(([url])=>url))
    .toEqual(['/api/v1/paper/2/orders/1/cancel'])
  expect(view.get('tbody').text()).toContain('已撤单')
  view.unmount()
})

test('已开盘但尚无日线时说明等待原因，采集后保留表单并要求手动撮合', async () => {
  let following: string | null = null
  const fetch = vi.fn(async (path: string) => {
    if (path.endsWith('/paper')) return Response.json({ accounts: [wallet], days: [day] })
    if (path.endsWith('/advance')) return Response.json({
      ...wallet, day: next, following: null, orders: [{ ...ticket, state: 'expired', reason: '开盘价高于买入限价' }]
    })
    return Response.json({ ...wallet, following, orders: [ticket] })
  })
  vi.stubGlobal('fetch', fetch)
  const view = mount(PaperDesk, { props: { status, running: false } })
  await flushPromises()
  expect(view.get('tbody').text()).toContain('待日线')
  expect(view.get('[role=status]').text()).toContain('不会在开盘时自动成交')
  expect(view.get('.replay button').attributes('disabled')).toBeDefined()
  await view.get('input[maxlength="6"]').setValue('600')
  const evening = { ...status, market_cutoff: next }
  await view.setProps({ status: evening })
  await view.get('.replay button').trigger('click')
  expect(view.emitted('update')).toHaveLength(1)
  following = next
  await view.setProps({status: {...evening, jobs: [
    { id: 3, kind: 'increment', state: 'success', message: '', started: '' }
  ]}})
  await flushPromises()
  expect(view.get<HTMLInputElement>('input[maxlength="6"]').element.value).toBe('600')
  expect(view.get('tbody').text()).toContain('待撮合')
  expect(view.get('.account-bar .primary').text()).toContain(next)
  expect(fetch.mock.calls.some(([path]) => path.endsWith('/advance'))).toBe(false)
  await view.get('.account-bar .primary').trigger('click')
  expect(view.get('.confirm-box').text()).toContain('1 笔旧委托将按 '+next)
  await view.get('.confirm-box .cancel').trigger('click')
  expect(fetch.mock.calls.some(([path]) => path.endsWith('/advance'))).toBe(false)
  await view.get('.account-bar .primary').trigger('click')
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  expect(view.get('tbody').text()).toContain('开盘价高于买入限价')
  view.unmount()
})

test('盘中买卖按方向查询现价，已有当日成交仍可卖昨仓，确认后仅走盘中接口', async () => {
  const code = '600001'
  const fresh = {...wallet, orders:[], available:1000000, minimum:100, maximum:1500, intraday_day:next,
    holdings:[{code,name:'测试',shares:200,available:100,locked_today:100,cost:100000,close:530,closes:[]}]}
  const fetch = vi.fn(async (path:string, init?:RequestInit) => {
    if (path.endsWith('/paper')) return Response.json({accounts:[wallet],days:[day]})
    if (path.includes('/intraday/'+code)) return Response.json({day,code,name:'测试',close:530,observed:next+'T10:30:00'})
    if (init?.method === 'POST') {
      expect(JSON.parse(String(init.body))).toEqual({code,shares:100,version:1,limit:530})
    }
    return Response.json(fresh)
  })
  vi.stubGlobal('fetch',fetch)
  const view = mount(PaperDesk,{props:{status,running:false,seed:{code,day:next}},global:{stubs:{MarketChart:true}}})
  await flushPromises()
  expect(view.text()).not.toContain('日线回放')
  expect(view.text()).toContain(next+' 10:30:00')
  expect(view.get('form .primary').text()).toBe('盘中模拟买入')
  await view.get('form').trigger('submit')
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  await view.get('tbody button:last-child').trigger('click')
  await flushPromises()
  expect(view.get('form .primary').text()).toBe('盘中模拟卖出')
  expect(fetch.mock.calls.some(([url])=>url.endsWith('/intraday/'+code+'?side=sell'))).toBe(true)
  await view.get('input[step="1"]').setValue(2)
  expect(view.get('form .primary').attributes('disabled')).toBeDefined()
  await view.get('input[step="1"]').setValue(1)
  await view.get('form').trigger('submit')
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  expect(fetch.mock.calls.filter(([,init])=>init?.method==='POST').map(([url])=>url))
    .toEqual(['/api/v1/paper/1/intraday','/api/v1/paper/1/intraday/sell'])
  view.unmount()
})

test('持仓、委托、成交、资金记录具有独立地址，切换和后退保留手动委托', async () => {
  const fetch = vi.fn(async (path:string) => {
    if (path.endsWith('/paper')) return Response.json({accounts:[wallet],days:[day]})
    if (path.includes('/intraday/')) return Response.json({day,code:'600001',name:'样本',close:530})
    return Response.json({...wallet,orders:[],ledger:[]})
  })
  vi.stubGlobal('fetch',fetch)
  history.replaceState(null, '', '#paper?account=1&tab=ledger')
  const view = mount(PaperDesk,{props:{status,running:false,seed:{code:'600001',day}},global:{stubs:{MarketChart:true}}})
  const switchTo = async (hash:string) => {
    history.replaceState(null,'',hash)
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    await flushPromises()
  }
  try {
    await flushPromises()
    expect(view.get('a[aria-current=page]').text()).toBe('资金记录')
    expect(view.get('table').attributes('aria-label')).toBe('资金记录')
    expect(view.findAll('nav a').map(link => link.attributes('href'))).toEqual(
      ['holdings','orders','trades','ledger'].map(key => '#paper?account=1&tab='+key)
    )
    expect(view.get<HTMLInputElement>('input[maxlength="6"]').element.value).toBe('600001')
    await view.get('input[step="0.01"]').setValue('5.21')
    await switchTo('#paper?account=1&tab=orders')
    expect(view.get('a[aria-current=page]').text()).toBe('委托')
    expect(view.get('.empty-position').text()).toContain('暂无委托记录')
    expect(view.find('table').exists()).toBe(false)
    await switchTo('#paper?account=1&tab=trades')
    expect(view.get('a[aria-current=page]').text()).toBe('成交')
    expect(view.get('.empty-position').text()).toContain('暂无成交记录')
    await switchTo('#paper')
    expect(view.get('a[aria-current=page]').text()).toBe('持仓')
    expect(view.get<HTMLInputElement>('input[step="0.01"]').element.value).toBe('5.21')
    expect(fetch.mock.calls.filter(([path])=>path.endsWith('/paper'))).toHaveLength(1)
    expect(fetch.mock.calls.some(([path])=>path.endsWith('/model-paper'))).toBe(false)
  } finally {
    view.unmount()
  }
})

test('量价账户只有当前计划及空仓原因，不出现研究模型或锁定的买入表单', async () => {
  const data = { ...wallet, orders: [], auto_intraday: true, intraday_trigger: 'flow', single_full: true }
  const signal = { model:'flow', strategy:'fill', eligible:0, ranking:[], day, ready:true, accounts:[1], pick:null, reason:'主板上涨占比未过半，本轮空仓' }
  const fetch = vi.fn(async (path: string) => {
    if (path.endsWith('/paper')) return Response.json({ accounts: [data], days: [day] })
    return Response.json(path.endsWith('/flow') ? signal : data)
  })
  vi.stubGlobal('fetch', fetch)
  const view = mount(PaperDesk, { props: {
    status: { ...status, discovery_enabled: true }, running: false, seed:{code:'600001',day}
  } })
  await flushPromises()
  const controls = view.get('.automation')
  expect(controls.get('a[href="#screener"]').text()).toBe('逆势补位')
  expect(controls.text()).toContain('09:30–09:40')
  expect(controls.text()).toContain('手动卖出')
  expect(controls.text()).toContain('新仓智能止盈')
  expect(controls.text()).toContain('未带入 600001')
  expect(controls.text()).not.toContain('反复上榜')
  expect(controls.find('a[href="#tasks"]').exists()).toBe(true)
  expect(controls.find('a[href="#logs?kind=auto_intraday&account=1"]').exists()).toBe(true)
  expect(view.text()).not.toContain('模型模拟盘')
  expect(view.text()).not.toContain('模拟策略对比')
  expect(view.get('.official-ranking').text()).toContain('主板上涨占比未过半')
  expect(view.find('form').exists()).toBe(false)
  expect(fetch.mock.calls.some(([path])=>path.includes('/intraday/'))).toBe(false)
  await view.setProps({status:{...status, discovery_enabled:false}})
  expect(view.text()).toContain('自动买入暂停')
  expect(view.get('.official-ranking').text()).toContain('不自动买入')
  view.unmount()
})

test('个人模拟盘按模型顺序显示全部正式入选，无论翻页或排序都只核验第一名', async()=>{
  const data={...wallet,orders:[],auto_intraday:true,intraday_trigger:'flow',single_full:true}
  const ranking=Array.from({length:12},(_,i)=>({rank:i+1,code:String(600001+i),name:'测试股'+(i+1),
    change:0.02,score:12-i,price:5+i/10,reason:'第'+(i+1)+'名入选原因'}))
  const signal={model:'flow',strategy:'fill',day,ready:true,accounts:[1],eligible:12,ranking,pick:ranking[0]}
  const fetch=vi.fn(async(path:string,init?:RequestInit)=>{
    expect(init?.method).toBeUndefined()
    if(path.endsWith('/flow')) return Response.json(signal)
    return Response.json(path.endsWith('/paper')?{accounts:[data],days:[day]}:data)
  })
  vi.stubGlobal('fetch',fetch)
  const view=mount(PaperDesk,{props:{status:{...status,discovery_enabled:true},running:false}})
  await flushPromises()
  const board=view.get('.official-ranking')
  expect(board.get('tbody tr').text()).toContain('600001')
  expect(board.get('tbody tr').text()).toContain('首名核验')
  expect(board.findAll('tbody tr')[1].text()).toContain('仅展示')
  await board.get('button[aria-label="下一页"]').trigger('click')
  expect(board.get('tbody').text()).toContain('600012')
  expect(board.get('tbody').text()).not.toContain('首名核验')
  expect(board.get('.ranking-head').text()).toContain('第 1 名　测试股1 600001')
  await board.get('button[aria-label="收盘价，升序排列"]').trigger('click')
  await board.get('button[aria-label="收盘价，降序排列"]').trigger('click')
  expect(board.get('tbody tr').text()).toContain('600012')
  expect(board.get('tbody tr').text()).toContain('仅展示')
  expect(view.get('.empty-position').text()).toContain('600001')
  expect(board.find('form').exists()).toBe(false)
  view.unmount()
})

test('周末不误报已结算至周五的日线缺口，仍提示实际未核验日', async () => {
  const friday = '2026-12-18'
  const data = { ...wallet, day: friday, orders: [], unverified_day: '' }
  vi.stubGlobal('fetch', vi.fn(async (path: string) => Response.json(
    path.endsWith('/paper') ? { accounts:[data], days:[friday] } : data
  )))
  const view = mount(PaperDesk, { props: { status: { ...status, market_cutoff:'2026-12-19' }, running:false } })
  await flushPromises()
  expect(view.find('.replay').exists()).toBe(false)
  await view.setProps({ status: { ...status, market_cutoff:'2026-12-20' } })
  expect(view.find('.replay').exists()).toBe(false)
  data.unverified_day = friday
  await view.get('[aria-label="刷新账户"]').trigger('click')
  await flushPromises()
  expect(view.get('.replay').text()).toContain('更新日线')
  view.unmount()
})

test('单股自动账户从可卖持仓打开卖单，取消和卖出均隐藏表单', async () => {
  const code = '600001'
  const holding = { code, name:'测试', shares:100, available:100, cost:50000, close:530, closes:[],
    exit_plan:{version:'official.shorten',age:4,due:8,note:'增益与方向均为正，延至第 8 日',scores:{gain:0.25,sign:0.15}} }
  const data = {...wallet, orders:[], auto_intraday:true, intraday_trigger:'flow',single_full:true, holdings:[holding]}
  const fetch = vi.fn(async (path:string, init?:RequestInit) => {
    if (path.endsWith('/paper')) return Response.json({ accounts:[data], days:[day] })
    if (path.includes('/intraday/'+code)) return Response.json({day,code,name:'测试',close:530,observed:next+'T10:30:00'})
    if (init?.method === 'POST') {
      return Response.json({...data,version:2,holdings:[],orders:[{...ticket,side:'sell',state:'filled',price:530}]})
    }
    return Response.json(data)
  })
  vi.stubGlobal('fetch',fetch)
  const view = mount(PaperDesk,{props:{status,running:false},global:{stubs:{MarketChart:true,OutlookPanel:true}}})
  await flushPromises()
  expect(view.find('form').exists()).toBe(false)
  await view.get('tbody button[aria-haspopup=dialog]').trigger('click')
  expect(view.get('dialog h2').text()).toContain('持有分析 · 测试 600001')
  expect(view.get('tbody').text()).toContain('智能止盈 · 第 8 日到期')
  expect(view.get('dialog').text()).toContain('方向评分 0.150')
  expect(view.get('dialog outlook-panel-stub').attributes('code')).toBe(code)
  await view.get('dialog [aria-label="关闭弹窗"]').trigger('click')
  expect(view.find('dialog').exists()).toBe(false)
  expect(view.get('a[aria-current=page]').text()).toBe('持仓')
  await view.get('tbody button:last-child').trigger('click')
  await flushPromises()
  expect(view.get('.order').text()).toContain('可卖 100 股')
  expect(view.find('input[maxlength="6"]').exists()).toBe(false)
  await view.get('.order-top button').trigger('click')
  expect(view.find('form').exists()).toBe(false)
  await view.get('tbody button:last-child').trigger('click')
  await flushPromises()
  await view.get('form').trigger('submit')
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  expect(fetch.mock.calls.filter(([,init]) => init?.method==='POST').map(([url]) => url))
    .toEqual(['/api/v1/paper/1/intraday/sell'])
  expect(view.text()).toContain('当前空仓')
  expect(view.find('form').exists()).toBe(false)
  view.unmount()
})

test('从指定账户进入和切换账户时不显示其他账户的量价信号', async () => {
  const active = { ...wallet, id:4, orders:[], auto_intraday:true, intraday_trigger:'flow', single_full:true }
  const manual = { ...wallet, orders:[], ledger:[] }
  let resolveSignal!: (response: Response) => void
  const pending = new Promise<Response>(done => { resolveSignal = done })
  vi.stubGlobal('fetch', vi.fn(async (path:string) => {
    if (path.endsWith('/paper')) return Response.json({accounts:[manual,active],days:[day]})
    if (path.endsWith('/flow')) return pending
    return Response.json(path.endsWith('/4') ? active : manual)
  }))
  history.replaceState(null,'','#paper?account=4')
  const view = mount(PaperDesk,{props:{status:{...status,discovery_enabled:true},running:false}})
  await flushPromises()
  expect(view.get('.automation').text()).toContain('逆势补位')
  history.replaceState(null,'','#paper?account=1&tab=ledger')
  window.dispatchEvent(new HashChangeEvent('hashchange'))
  await flushPromises()
  resolveSignal(Response.json({model:'flow', accounts:[4], day, ready:true, reason:'旧计划'}))
  await flushPromises()
  expect(view.get('.automation').text()).toContain('手动交易')
  expect(view.get('a[aria-current=page]').text()).toBe('资金记录')
  expect(view.find('form').exists()).toBe(true)
  expect(view.text()).not.toContain('旧计划')
  view.unmount()
})
