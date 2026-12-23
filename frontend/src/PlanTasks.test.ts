// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import JobLog from '@/JobLog.vue'
import { logTarget } from '@/logLink'
import PlanTasks from '@/PlanTasks.vue'
import type {Status} from '@/market'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  sessionStorage.clear()
})

const status:Status = {
  latest:null, schedule:{enabled:true,run_time:'18:30',retry_minutes:30,sync_market:false},
  jobs:[
    {id:4,kind:'daily',message:'归档完成',state:'success',started:'2026-12-16 18:30:00'},
    {id:3,kind:'increment',message:'日线校验',state:'success',started:'2026-12-16 18:31:00'},
    {id:2,kind:'auto_buy',account:1,message:'账户一记录',state:'success',started:'2026-12-16 18:32:00'},
    {id:1,kind:'auto_buy',account:2,message:'账户二记录',state:'failed',started:'2026-12-16 18:32:00'}
  ]
}
test('表头和任务行共用计划弹窗，取消不写入，失败保留修改，保存后回到任务列表', async () => {
  const updated = { ...status.schedule, run_time: '19:15' }
  const request = vi.fn()
    .mockResolvedValueOnce(Response.json({ accounts: [], days: [] }))
    .mockResolvedValueOnce(Response.json({ detail: '已有任务' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json(updated))
  vi.stubGlobal('fetch', request)
  const view = mount(PlanTasks, { attachTo: document.body, props: { status, running: false } })
  await flushPromises()
  expect(view.find('dialog').exists()).toBe(false)
  await view.get('.bar [aria-haspopup="dialog"]').trigger('click')
  expect(view.get('dialog h2').text()).toBe('设置时间与重试')
  await view.get('dialog [role="combobox"][aria-label="执行时间"]').trigger('click')
  const time = view.findAll('dialog [role="option"]').find(item => item.text() === '19:15')!
  await time.trigger('click')
  expect(view.get('dialog').get('select').element.value).toBe('19:15')
  await view.get('dialog .actions button[type="button"]').trigger('click')
  expect(view.find('dialog').exists()).toBe(false)
  expect(request).toHaveBeenCalledTimes(1)
  await view.get('[aria-label="沪深日线更新设置"]').trigger('click')
  expect(view.get('dialog').get('select').element.value).toBe('18:30')
  await view.get('dialog').trigger('cancel')
  expect(view.find('dialog').exists()).toBe(false)
  await view.get('[aria-label="晚间归档设置"]').trigger('click')
  await view.get('dialog').get('select').setValue('19:15')
  await view.get('dialog button[type="submit"]').trigger('click')
  await flushPromises()
  expect(view.get('dialog [role="status"]').text()).toContain('已有任务')
  expect(view.get('dialog').get('select').element.value).toBe('19:15')
  await view.get('dialog button[type="submit"]').trigger('click')
  await flushPromises()
  expect(view.emitted('saved')).toEqual([[updated]])
  expect(view.find('dialog').exists()).toBe(false)
  expect(view.get('[aria-label="晚间归档执行日志"]').attributes('href')).toBe('#logs?kind=daily')
  view.unmount()
})

test('模型对照独立启停并跳转对应日志',async()=>{
  const request=vi.fn(async(path:string,options?:RequestInit)=>{
    if (path.endsWith('model-paper/schedule')) {
      expect(options?.method).toBe('PUT')
      expect(JSON.parse(String(options?.body))).toEqual({enabled:true})
      return Response.json({enabled:true})
    }
    return Response.json({accounts:[],days:[]})
  })
  vi.stubGlobal('fetch',request)
  const view=mount(PlanTasks,{props:{status,running:false,research:true}})
  await flushPromises()
  expect(view.text()).not.toContain('盘中模拟买入')
  expect(view.get('a[href="#models"]').text()).toContain('看对照')
  expect(view.get('[aria-label="模型对照执行日志"]').attributes('href')).toBe('#logs?kind=model_paper')
  await view.get('[aria-label="模型对照开启"]').trigger('click')
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  expect(view.emitted('refresh')).toHaveLength(1)
  view.unmount()
})

test('按任务和账户定位日志，自动买入需确认后按账户版本提交',async()=>{
  const account = {auto_intraday:false,single_full:false,id:1,day:'2026-12-16',version:3,auto_buy:false}
  const fetch = vi.fn(async(path:string,init?:RequestInit)=>{
    if(path.endsWith('/paper/1/auto-intraday')){
      expect(init?.method).toBe('PUT')
      const body = JSON.parse(String(init?.body))
      expect(body).toEqual({version:3,enabled:true,trigger:'flow',single_full:true})
      Object.assign(account, {auto_intraday:true,intraday_trigger:body.trigger,single_full:body.single_full})
      return Response.json(account)
    }
    return Response.json({accounts:[account,{...account,id:2}],days:[account.day]})
  })
  vi.stubGlobal('fetch',fetch)
  const view=mount(PlanTasks,{props:{status,running:false}})
  await flushPromises()
  expect(view.find('.logs').exists()).toBe(false)
  expect(view.text()).not.toContain('收盘模拟买入')
  const link = view.get('[aria-label="盘中模拟买入 · 账户 1执行日志"]').attributes('href')
  expect(link).toBe('#logs?kind=auto_intraday&account=1')
  const intradayLink = view.get('[aria-label="盘中模拟买入 · 账户 2执行日志"]').attributes('href')
  expect(logTarget(intradayLink ?? '')).toMatchObject({kind:'auto_intraday',account:2})
  const target=logTarget('#logs?kind=auto_buy&account=1')!
  const logs=mount(JobLog,{props:{status,fixedKind:target.kind,account:target.account}})
  expect(logs.text()).toContain('账户一记录')
  expect(logs.text()).not.toContain('账户二记录')
  logs.unmount()
  expect(view.text()).not.toContain('模型对照')
  expect(view.text()).not.toContain('收盘初选')
  await view.setProps({research:true})
  expect(view.get('[aria-label="收盘初选执行日志"]').attributes('href')).toBe('#logs?kind=preview')
  expect(view.get('[aria-label="收盘复核执行日志"]').attributes('href')).toBe('#logs?kind=recheck')
  await view.setProps({research:false})
  const live = () => view.get('[aria-label="盘中模拟买入 · 账户 1开启"]')
  await live().trigger('click')
  expect(view.emitted('notify')?.at(-1)?.[0]).toContain('请先开启盘中发现')
  await view.setProps({status:{...status,discovery_enabled:true}})
  await live().trigger('click')
  await view.get('.confirm-box .cancel').trigger('click')
  expect(fetch).toHaveBeenCalledTimes(1)
  await live().trigger('click')
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  expect(view.get('[aria-label="沪深日线更新执行日志"]').attributes('href')).toBe('#logs?kind=increment')
  expect(view.get('[aria-label="晚间归档执行日志"]').attributes('href')).toBe('#logs?kind=daily')
  expect(view.find('[aria-label="盘中模拟买入 · 账户 1关闭"]').exists()).toBe(true)
  expect(account).toMatchObject({auto_intraday:true,intraday_trigger:'flow'})
  expect(view.find('select[aria-label="账户 1 盘中条件"]').exists()).toBe(false)
  expect(account.single_full).toBe(true)
  expect(account.auto_buy).toBe(false)
  view.unmount()
})

test('逆势补位自动匹配单股全仓，确认前不写入，旧计划需明确切换', async () => {
  const account = { id: 4, day: '2026-12-16', version: 5, auto_intraday: true, intraday_trigger:'breakout', single_full: false }
  const writes: object[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/paper/4/auto-intraday')) {
      const body = JSON.parse(String(init?.body))
      writes.push(body)
      Object.assign(account, { version: account.version + 1, auto_intraday: true,
        intraday_trigger: body.trigger, single_full: body.single_full })
      return Response.json(account)
    }
    return Response.json({ accounts: [account], days: [account.day] })
  }))
  const view = mount(PlanTasks, { props: { status: { ...status, discovery_enabled: true }, running: false } })
  await flushPromises()
  const switchPlan = () => view.findAll('button').find(b=>b.text()==='切换至正式首名')!.trigger('click')
  await switchPlan()
  const dialog = view.get('.confirm-box')
  expect(dialog.text()).toContain('逆势补位')
  expect(dialog.text()).toContain('单股全仓')
  expect(dialog.text()).toContain('09:30–09:40')
  expect(dialog.text()).toContain('101%')
  expect(dialog.text()).toContain('低于 3%')
  expect(dialog.text()).toContain('不递补')
  expect(dialog.text()).not.toContain('两轮')
  await dialog.get('.cancel').trigger('click')
  expect(writes).toHaveLength(0)
  await switchPlan()
  await view.get('.confirm-box .approve').trigger('click')
  await flushPromises()
  expect(writes).toEqual([{ version: 5, enabled: true, trigger: 'flow', single_full: true }])
  expect(view.find('[aria-label="账户 4 切换仓位"]').exists()).toBe(false)
  expect(view.text()).toContain('逆势补位 · 第 1 名')
  expect(view.text()).not.toContain('旧计划 · 缩量突破确认')
  view.unmount()
})
