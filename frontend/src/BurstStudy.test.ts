// @vitest-environment jsdom
import { mount,flushPromises } from '@vue/test-utils'
import { expect,test,vi } from 'vitest'
import BurstStudy from '@/BurstStudy.vue'
import { selectedStrategy } from '@/strategy'

test('连板可回到信号日、显示落空，最新观察不带后续标记',async()=>{
  expect(selectedStrategy('#screener?strategy=burst')).toBe('burst')
  const hit={day:'2024-01-02',end:'2024-01-09',code:'600001',multiple:2,price:5,
    hit:true,caps:['2024-01-03','2024-01-04'],peak:21,allowed:true,closed:true,
    entry:'2024-01-03',exit:'2024-01-10',net:2}
  const report={end:'2024-01-11',qualified:[],results:[],
    cases:{chain:[{...hit,code:'600002',hit:false,caps:[]},hit],jump:[]},
    current:{chain:[{...hit,code:'600003',change:2,r5:4,score:.04,threshold:.02}],jump:[]}}
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json(report)))
  const view=mount(BurstStudy,{props:{latest:'2024-01-12'},
    global:{stubs:{TimingStudy:true,MarketChart:{props:['day','code','replay'],template:'<div class="chart">{{ day }} {{ code }} {{ replay?.caps.join() }}</div>'}}}})
  const click=(label:string)=>view.findAll('button').find(b=>b.text()===label)!.trigger('click')
  try {
    await flushPromises()
    await click('五日内连板')
    await flushPromises()
    const chart=()=>view.get('.chart').text()
    expect(chart()).toContain('2024-01-10 600001')
    expect(chart()).toContain('2024-01-03')
    await click('回到信号日')
    expect(chart()).toBe('2024-01-02 600001')
    await click('最近落空')
    expect(chart()).toContain('600002')
    await click('截止日观察')
    expect(chart()).toBe('2024-01-11 600003')
    expect(view.get('.alert').text()).toContain('历史观察')
    await click('三日内急涨')
    expect(view.find('.chart').exists()).toBe(false)
  } finally {
    view.unmount()
    vi.unstubAllGlobals()
  }
})
