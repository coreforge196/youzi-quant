// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import ModelPaper from '@/ModelPaper.vue'
import type { Status } from '@/market'

const account = {
  key:'trial',name:'试验组',hold:3,dynamic:true,capital:40000,balance:40150,profit:150,total:.375,
  realized:200,floating:-50,fees:5,drawdown:-.1,win:50,closed:2,
  positions:[{code:'600001',entry:'2026-12-16',shares:100,cost:540,value:490,profit:-50,trigger:'2026-12-17',reason:'止损'}],
  pending:[{code:'600002',signal:'2026-12-17',shares:200,limit:6.3}],
  trades:[{code:'600003',signal:'2026-12-10',entry:'2026-12-11',exit:'2026-12-15',shares:100,profit:200,net:2.5,reason:'跟踪止盈',at_open:true}]
}
const empty = {
  ...account,key:'other',name:'对照组',hold:1,dynamic:false,balance:40000,profit:0,total:0,
  realized:0,floating:0,fees:0,drawdown:0,win:null,closed:0,positions:[],pending:[],trades:[]
}
const overview = {
  enabled:true,started:'2026-12-10 17:00:00',day:'2026-12-17',message:'已结算',accounts:[account,empty]
}
const status:Status = {latest:null,jobs:[]}
afterEach(() => {
  vi.unstubAllGlobals()
  history.replaceState(null,'',location.pathname)
})

test('按路由读取指定对照账户，包含无交易的策略，不提交委托', async()=>{
  const fetch = vi.fn(async()=>Response.json(overview))
  vi.stubGlobal('fetch',fetch)
  const view = mount(ModelPaper,{props:{status,preferred:'trial'}})
  try {
    await flushPromises()
    expect(view.get('[aria-label="对照账户持仓"]').text()).toContain('600001')
    expect(view.get('a[href="#models"]').text()).toBe('返回列表')
    await view.get('select[aria-label="选择对照账户"]').setValue('other')
    expect(location.hash).toBe('#models?model=other')
    await view.setProps({ preferred:'other' })
    expect(view.text()).toContain('暂无对照账户持仓')
    expect(fetch).toHaveBeenCalledExactlyOnceWith('/api/v1/model-paper',{})
  } finally { view.unmount() }
})

test('默认只列有记录的对照账户，展开后可查看所有策略',async()=>{
  const fetch = vi.fn(async()=>Response.json(overview))
  vi.stubGlobal('fetch',fetch)
  const view = mount(ModelPaper,{props:{status}})
  const click = (label:string)=>view.findAll('button').find(b=>b.text()===label)!.trigger('click')
  try {
    await flushPromises()
    expect(fetch).toHaveBeenCalledExactlyOnceWith('/api/v1/model-paper',{})
    expect(view.get('a[href="#researchTasks"]').text()).toBe('管理计划')
    expect(view.get('a[href="#logs?kind=train"]').text()).toBe('训练日志')
    const table = view.get('[aria-label="对照账户列表"]')
    expect(table.text()).toContain('40,150.00')
    expect(table.findAll('tbody tr')).toHaveLength(1)
    expect(table.get('a[href="#models?model=trial"]').text()).toBe('查看明细')
    await click('查看全部 2 个账户')
    expect(table.findAll('tbody tr')[1].get('[data-field="胜率"]').text()).toBe('—')
    await view.setProps({preferred:'trial'})
    expect(view.get('[aria-label="对照账户持仓"]').text()).toContain('-50.00')
    await click('待买入')
    expect(view.get('[aria-label="对照账户待买入委托"]').text()).toContain('6.30')
    await click('已平仓')
    expect(view.get('[aria-label="对照账户平仓记录"]').text()).toContain('跟踪止盈')
    expect(view.text()).toContain('+2.50%')
    await view.setProps({preferred:undefined})
    expect(view.get('[aria-label="对照账户列表"]').findAll('tbody tr')).toHaveLength(2)
    await click('只看有记录的账户')
    expect(view.get('[aria-label="对照账户列表"]').findAll('tbody tr')).toHaveLength(1)
    expect(fetch).toHaveBeenCalledTimes(1)
  } finally { view.unmount() }
})

test('没有委托或成交时收起空表，说明研究与个人模拟盘的边界',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({...overview,accounts:[empty]})))
  const view = mount(ModelPaper,{props:{status}})
  try {
    await flushPromises()
    expect(view.text()).toContain('不影响个人模拟盘')
    expect(view.text()).toContain('目前没有委托、持仓或平仓记录')
    expect(view.find('table').exists()).toBe(false)
    await view.get('.row-filter button').trigger('click')
    expect(view.get('a[href="#models?model=other"]').text()).toBe('查看明细')
    await view.get('.state button').trigger('click')
    expect(view.text()).toContain('日线核验至 2026-12-17')
  } finally { view.unmount() }
})

test('结束训练后刷新，较早发出的请求不能覆盖最新账本',async()=>{
  let first!:(response:Response)=>void
  const fetch = vi.fn()
    .mockImplementationOnce(()=>new Promise(resolve=>{first=resolve}))
    .mockResolvedValueOnce(Response.json(overview))
    .mockRejectedValueOnce(new Error('读取失败'))
  vi.stubGlobal('fetch',fetch)
  const job = {id:1,kind:'train',state:'running',message:'',started:''} as const
  const view = mount(ModelPaper,{props:{status:{...status,jobs:[job]}}})
  try {
    await view.setProps({status:{...status,jobs:[{...job,state:'success'}]}})
    await flushPromises()
    first(Response.json({...overview,day:'2026-12-16',message:'旧状态'}))
    await flushPromises()
    expect(view.get('[role=status]').text()).toContain('已结算')
    await view.get('.section-title button').trigger('click')
    await flushPromises()
    expect(view.get('[role=alert]').text()).toContain('读取失败')
    expect(view.get('[role=status]').text()).toContain('已结算')
  } finally { view.unmount() }
})
