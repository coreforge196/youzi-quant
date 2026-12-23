// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import Discovery from '@/Discovery.vue'
import { bounds, rankOrder, reason, type Observation } from '@/discovery'

const tick={name:'样本甲', previous:10, price:10.12, change:1.2, time:'10:03:00', open:10, peak:2}
const item:Observation={initial:tick,current:tick,first:'2026-12-17 10:03:08',tracked:false,
  state:'active',code:'600001',follow:null}
afterEach(()=>vi.unstubAllGlobals())

test('全部已评分股票可翻页，按本轮评分排序，展开复盘时缺报价保留空值',async()=>{
  const detail={ma5:10,ma10:10,volume:1,amount:1,retreat:0.8,deviation:1.2,
    parts:{trend:0,position:15.2,liquidity:10,volume:13.3,retreat:9.3}}
  const rows=Array.from({length:11},(_,i)=>({...item,code:String(600001+i),
    rating:{...detail,rank:11-i,total:40+i}}))
  expect([...rows].sort(rankOrder)[0].code).toBe('600011')
  const group={valid:0,total:10,mean:null,up:0}
  const result={today:'2026-12-17',band:[1,15],days:[],rounds:[],
    scan:{day:'2026-12-17',id:2,rated:11,rating_version:'watch-v1',total:11,valid:11,
      rows:Object.fromEntries(rows.map(r=>[r.code,r])),
      comparison:{reference:item.first,top:group,rest:{...group,total:1},all:{...group,total:11}}}}
  vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>result})))
  const view=mount(Discovery,{props:{status:{jobs:[],latest:null},running:false},
    global:{stubs:{MinuteChart:true}}})
  await flushPromises()
  expect(view.get('.detail').text()).toContain('第 1 / 11 名')
  expect(view.get('summary').text()).toContain('暂无后续报价')
  await view.findAll('.tabs button')[0].trigger('click')
  expect(view.get('.pagination').text()).toContain('共 11 条')
  expect(view.get('table').text()).not.toContain('600001')
  await view.get('[aria-label="下一页"]').trigger('click')
  expect(view.get('table').text()).toContain('600001')
  expect(view.get('.detail').text()).toContain('昨日量能')
  view.unmount()
})

test('按分换算边界，区分严格开盘价、涨幅下限和价格上限',()=>{
  expect(bounds(item,[1,15])).toEqual({floor:'10.10',peak:'10.30',ceiling:null})
  const current={...tick,previous:14.73,open:14.91,price:14.95}
  expect(bounds({...item,current},[1,15])).toEqual({floor:'14.92',peak:'15.18',ceiling:'15.00'})
  expect(bounds({...item,current:{...tick,previous:4.45,open:4.41,price:4.50}},[1,15])?.floor).toBe('4.50')
  expect(bounds({...item,state:'ended'},[1,15])).toBeUndefined()
})

test('缺报和失效原因区分展示',()=>{
  expect(reason({...item,current:null})).toContain('暂停判断')
  expect(reason({...item,current:{...tick,peak:3}})).toContain('3%')
  expect(reason({...item,current:{...tick,outside:true}})).toContain('范围')
  expect(reason({...item,current:{...tick,change:0.9}})).toContain('低于 1%')
})

test('按昨日名单筛选并回看指定轮次，手动扫描回到最新',async()=>{
  const result={today:'2026-12-17',band:[1,15],days:['2026-12-17'],
    rounds:[{id:1,observed:item.first}],
    scan:{day:'2026-12-17',prior:'2026-12-16',id:1,total:2,valid:2,tracked_available:true,
      rows:{a:item,b:{...item,tracked:true,code:'600002',initial:{...tick,name:'样本乙'}}}}}
  const request=vi.fn(async()=>({ok:true,json:async()=>result}))
  vi.stubGlobal('fetch',request)
  const view=mount(Discovery,{props:{status:{jobs:[],latest:null},running:false},
    global:{stubs:{MinuteChart:true}}})
  await flushPromises()
  await view.findAll('.tabs button').find(b=>b.text().includes('昨日名单外'))!.trigger('click')
  expect(view.get('table').text()).not.toContain('样本乙')
  expect(view.get('table').text()).toContain('样本甲')
  await view.findAll('.tabs button').find(b=>b.text().includes('昨日入选'))!.trigger('click')
  expect(view.get('.detail').text()).toContain('样本乙')
  await view.get('[aria-label="回看扫描时刻"]').setValue('1')
  expect(request).toHaveBeenCalledWith('/api/v1/discovery?scan_id=1',{})
  await view.get('.primary').trigger('click')
  expect(view.emitted('scan')).toHaveLength(1)
  view.unmount()
})
