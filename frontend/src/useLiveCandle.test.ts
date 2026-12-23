// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { useLiveCandle } from '@/useLiveCandle'
import type { Bar } from '@/market'

const prior='2026-12-17'
const tick={state:'snapshot',code:'600001',prior,previous:5,bar:['2026-12-18',5.2,5,5.4,5,100,5]}
const verified=vi.fn()
const component=defineComponent({
  props:{live:Boolean,code:{type:String,required:true}},
  setup(props) {
    const bars=ref<Bar[]>([[prior,5,5,5,5,100,5]])
    return {...useLiveCandle(props,bars,verified),bars}
  },
  template:'<p>{{snapshot?.code}} {{message}}</p>'
})
afterEach(()=>{
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

test('同一根临时日 K 刷新、撤下和转正式，卸载后停止请求',async()=>{
  vi.useFakeTimers({toFake:['setTimeout','clearTimeout']})
  const fetch=vi.fn().mockResolvedValueOnce(Response.json(tick))
    .mockResolvedValueOnce(Response.json({...tick,previous:4.9}))
    .mockResolvedValueOnce(Response.json({state:'verified'}))
  vi.stubGlobal('fetch',fetch)
  const view=mount(component,{props:{code:tick.code,live:true}})
  await flushPromises()
  expect(view.text()).toBe(tick.code)
  expect(view.vm.bars).toHaveLength(1)
  await vi.advanceTimersByTimeAsync(30000)
  await flushPromises()
  expect(view.text()).toContain('仅显示已核验日线')
  await vi.advanceTimersByTimeAsync(30000)
  await flushPromises()
  expect(verified).toHaveBeenCalledOnce()
  view.unmount()
  await vi.advanceTimersByTimeAsync(30000)
  expect(fetch).toHaveBeenCalledTimes(3)
})

test('回放不请求当日报价，切股时忽略旧响应',async()=>{
  let release!:(response:Response)=>void
  const fetch=vi.fn().mockImplementationOnce(()=>new Promise(resolve=>{release=resolve}))
    .mockResolvedValueOnce(Response.json({...tick,code:'600002'}))
  vi.stubGlobal('fetch',fetch)
  const view=mount(component,{props:{code:tick.code,live:false}})
  expect(fetch).not.toHaveBeenCalled()
  await view.setProps({live:true})
  await view.setProps({code:'600002'})
  await flushPromises()
  release(Response.json(tick))
  await flushPromises()
  expect(view.text()).toBe('600002')
  view.unmount()
})
