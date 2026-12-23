// @vitest-environment jsdom
import { mount,flushPromises } from '@vue/test-utils'
import { test, expect, vi } from 'vitest'
import ActiveFlow from '@/ActiveFlow.vue'

test('仅展示重复上榜，切换量价范围时不虚构记录',async()=>{
  const row={price:5,name:'测试',code:'600001',r5:1,r20:4,distance:1.5,amount:3,active:2,
    buy_days:2,evidence:[{day:'2026-01-06',name:'某营业部',stocks:5}]}
  const data={start:'2026-01-05',end:'2026-01-30',covered:20,
    rows:[row,{...row,name:'未上榜',code:'600002',buy_days:0,evidence:[]}]}
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json(data)))
  const view=mount(ActiveFlow,{global:{stubs:{MarketChart:true}}})
  try {
    await flushPromises()
    expect(view.text()).toContain('某营业部')
    expect(view.text()).not.toContain('600002')
    const click=(name:string)=>view.findAll('button').find(b=>b.text().includes(name))!.trigger('click')
    await click('全部量价达标')
    await click('600002')
    expect(view.text()).toContain('窗口内未见符合口径的记录')
    expect(view.text()).not.toContain('某营业部')
  } finally {
    view.unmount()
    vi.unstubAllGlobals()
  }
})
