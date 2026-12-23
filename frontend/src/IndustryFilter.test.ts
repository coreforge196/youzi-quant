// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { afterEach, expect, test, vi } from 'vitest'
import IndustryFilter from '@/IndustryFilter.vue'
import { useIndustry, type IndustryFilterState } from '@/industry'

afterEach(()=>vi.unstubAllGlobals())

test('推荐保留全部十四只，强势行业和题材同档保留原顺序，完整名单不受影响',async()=>{
  const rows=Array.from({length:14},(_,i)=>({code:String(i)}))
  const stats={strong:true,count:5,up:4,mean:2}
  const at='2026-12-17T11:40:00'
  const data={at,vintage:'2026-09-24',close_day:'2026-12-16',
    mapping:Object.fromEntries(rows.map((r,i)=>[r.code,i===13?'A':i===12?'B':'C'])),
    sectors:{A:{label:'软件',topics:['人工智能'],close:null},B:{label:'食品',topics:[],close:stats},
      C:{label:'医药',topics:[],close:null}},
    topics:{人工智能:{risks:0,article:{tone:'积极措辞',status:'媒体报道'}}}}
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json(data)))
  let model!:IndustryFilterState
  const wrapper=mount(defineComponent({
    setup(){
      model=useIndustry(()=>at,()=>rows)
      return ()=>h(IndustryFilter,{model})
    }
  }))
  await flushPromises()
  expect(wrapper.get('.ranking button[aria-pressed=true]').text()).toContain('研究观察')
  expect(model.rankCandidates(rows).map(r=>r.code)).toEqual(['12','13','0','1','2','3','4','5','6','7','8','9','10','11'])
  await wrapper.get('input[type=checkbox]').setValue(true)
  expect(model.rankCandidates(rows.filter(r=>model.matches(r.code)))).toEqual([rows[12]])
  model.reset()
  model.topic='人工智能'
  expect(rows.filter(r=>model.matches(r.code))).toEqual([rows[13]])
  await wrapper.findAll('.ranking button')[1].trigger('click')
  expect(model.rankCandidates(rows)).toEqual(rows)
  wrapper.unmount()
})
