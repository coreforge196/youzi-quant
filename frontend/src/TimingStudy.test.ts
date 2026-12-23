// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import TimingStudy from '@/TimingStudy.vue'

test('启动前只画观察日，事后收益、排名和命中分开',async()=>{
  const sample = {day:'2024-02-01',code:'600001',name:'测试',r5:2,multiple:1.2,k:60,d:50,macd:1,price:5,
    rank:7,pool:123,reason:'非首名',buy:false,opening:5.5,kind:'latest'}
  const study = {end:'2024-02-06',qualified:false,current:[],scored:125,recent:[{...sample,state:'开盘不符合'}],
    examples:[sample],results:[{key:'gate',hold:2,stress:false,start:'2024-01-02',hits:1,n:10,closed:5,
      bought:7,speed:[0,1,0],mature:3,touch:[1,0],reached:[0,0],realized:[0,0],win:40,total:-5,drawdown:-7}]}
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json(study)))
  const wrapper = mount(TimingStudy,{props:{timing:true,latest:'2024-02-07'},
    global:{stubs:{MarketChart:{props:['day'],template:'<div class="date">{{ day }}</div>'}}}})
  try {
    await flushPromises()
    const click=(name:string)=>wrapper.findAll('button').find(b=>b.text()===name)!.trigger('click')
    expect(wrapper.text()).toContain('历史结果')
    expect(wrapper.text()).toContain('当天没有达到门槛')
    expect(wrapper.text()).toContain('开盘不符合')
    await click('五股回看')
    expect(wrapper.text()).toContain('7 / 123')
    await click('看前一天')
    expect(wrapper.get('.date').text()).toBe(sample.day)
    await click('账户回测')
    expect(wrapper.text()).toContain('1 / 10')
    expect(wrapper.text()).toContain('-5.00%')
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})
