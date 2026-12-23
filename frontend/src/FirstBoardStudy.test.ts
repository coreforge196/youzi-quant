// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { test, expect, vi } from 'vitest'
import FirstBoardStudy from '@/FirstBoardStudy.vue'

test('留出案例切换首板前与最长段，命中和可成交分别展示', async () => {
  const latest = {day:'2026-12-10',previous:'2026-12-09',end:'2026-12-11',streak:2}
  const longest = {day:'2026-11-12',previous:'2026-11-11',end:'2026-11-16',streak:3}
  const result = {start:'2024-01-02',stress:false,key:'gate',n:20,hits:5,tradable:2,captured:1,
    total:-8,win:20,drawdown:-12,months:8,target:0,closed:10}
  const data = {total:123,qualified:false,end:'2026-12-17',results:[result],
    examples:[{code:'600001',name:'测试',latest,longest,n:10,hits:2}]}
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json(data)))
  const view = mount(FirstBoardStudy,{global:{stubs:{
    MarketChart:{props:['day'], template:'<div class="chart">{{ day }}</div>'}
  }}})
  try {
    await flushPromises()
    expect(view.text()).toContain('命中 5 次二板，其中 2 次符合开盘买入条件')
    const click = (name:string) => view.findAll('button').find(b=>b.text()===name)!.trigger('click')
    await click('看走势')
    expect(view.get('.chart').text()).toBe(latest.end)
    await click('回到首板前')
    expect(view.get('.chart').text()).toBe(latest.previous)
    await click('2024 年以来最长')
    expect(view.get('.chart').text()).toBe(longest.previous)
  } finally {
    view.unmount()
    vi.unstubAllGlobals()
  }
})
