// @vitest-environment jsdom
/** 合并展示与自动核验彼此独立。 */
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import AllRecommendations from '@/AllRecommendations.vue'
import type { FlowCandidate, FocusBoard, WaveMatch } from '@/flow'

const day='2026-12-18'

test('回踩可搜索和跳转，不能混入正式推荐或改写原有计数',async()=>{
  const coils=[{name:'测试回踩',code:'600008',price:5,change:-.02,ratio:.76,active:2,amount:1.4,draw:.04}]
  const view=mount(AllRecommendations,{props:{day,rows:[],waves:{ready:true,items:[],coils,reason:''}}})
  expect(view.text()).not.toContain('测试回踩')
  await view.findAll('nav button').find(b=>b.text().includes('缩量回踩'))!.trigger('click')
  expect(view.text()).toContain('0.76 倍')
  expect(view.text()).toContain('4.00%')
  expect(view.get('tbody a').attributes('href')).toBe('#quotes?code=600008&day='+day)
  await view.get('input[type=search]').setValue('600009')
  expect(view.text()).not.toContain('测试回踩')
  await view.findAll('nav button')[0].trigger('click')
  expect(view.text()).not.toContain('测试回踩')
  view.unmount()
})

test('资金关注可以补充初筛外股票，重复来源只出现一次，可核对行业、消息和风险',async()=>{
  const stock={
    code:'600099', name:'测试港', price:5,change:.02,amount5:3.5,liquid_days:5,active5:1,active20:3,
    bursts:1,up_share:.65,industry:'水上运输业',rank:2,size:20,breadth:.8,public_buy_days:null,
    sustained:true,grade:'多项共振',reason:'行业走强',
    article:{title:'测试港中标',scope:'个股',cue:'积极措辞',link:'https://example.org/news',source:'测试报道',
      published:day+'T16:00:00',first_seen:day+'T16:20:00'}
  }
  const focus:FocusBoard={
    at:day+'T18:00:00',latest:day+'T16:00:00',market:.6,reports:1,vintage:'2026-09-24',
    items:[stock,{...stock,code:'600001',sustained:false,article:null,grade:'活跃不足'}]
  }
  const view=mount(AllRecommendations,{props:{day,rows,waves:{ready:true,reason:'',items:items.slice(0,1)},focus}})
  expect(view.get('nav').text()).toContain('研究总览 3')
  expect(view.get('tbody tr').text()).toContain('600001')
  expect(view.get('tbody').text()).not.toContain('测试港')
  await view.findAll('nav button').find(b=>b.text().includes('研究总览'))!.trigger('click')
  expect(view.get('tbody tr').text()).toContain('测试港')
  expect(view.findAll('tbody tr')[1].text()).toContain('潜龙蓄势')
  await view.findAll('nav button')[1].trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  await view.get('tbody button').trigger('click')
  expect(view.get('dialog').text()).toContain('资料不全')
  expect(view.get('dialog a').attributes('href')).toBe('https://example.org/news')
  await view.get('button[aria-label="关闭弹窗"]').trigger('click')
  expect(view.find('dialog').exists()).toBe(false)
  view.unmount()
})
const items:WaveMatch[]=Array.from({length:14},(_,i)=>({
  code:String(600001+i), name:'样本'+(i+1), rank:i+1, price:5, change:.01,
  models:i===0?['潜龙蓄势','龙回头']:['主升引擎'], reason:'研究依据'+i
}))
const rows:FlowCandidate[]=[0,15].map((i,j)=>({
  code:String(600001+i), name:'样本'+(i+1), rank:j+1, state:'eligible', price:5,
  reason:'正式依据'+j, change:.01, sector:.75, change5:.04, multiple:.8, ma20:.03,
  peak:-.02, trend:true, checks:null, score:.01, growth:.01
}))
test('两个来源去重，保留全部依据、正式次名和第二页的研究观察',async()=>{
  const view=mount(AllRecommendations,{props:{day,rows,waves:{ready:true,reason:'',items}}})
  expect(view.get('nav').text()).toContain('研究总览 15')
  expect(view.findAll('tbody tr')).toHaveLength(2)
  await view.findAll('nav button')[1].trigger('click')
  expect(view.get('tbody tr').text()).toContain('潜龙蓄势、龙回头')
  expect(view.get('tbody tr').text()).toContain('正式依据0')
  expect(view.get('tbody tr').text()).toContain('研究依据0')
  expect(view.findAll('tbody tr')[1].text()).toContain('600016')
  await view.get('button[aria-label="下一页"]').trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(5)
  expect(view.get('tbody').text()).toContain('600014')
  await view.get('input[type=search]').setValue('600001')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  expect(view.get('tbody a').attributes('href')).toBe('#quotes?code=600001&day='+day)
  await view.findAll('nav button')[2].trigger('click')
  await view.get('select[aria-label="研究形态"]').setValue('龙回头')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  await view.findAll('nav button')[0].trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(2)
  expect(rows[0].rank).toBe(1)
  view.unmount()
})

test('研究不可用时只展示正式入选，切换空批次不遗留旧数据',async()=>{
  const view=mount(AllRecommendations,{props:{day,rows,waves:{ready:false,reason:'未核验',items}}})
  expect(view.find('[role=alert]').exists()).toBe(false)
  expect(view.findAll('tbody tr')).toHaveLength(2)
  await view.setProps({rows:[],waves:{ready:true,reason:'',items:[]}})
  expect(view.findAll('tbody tr')).toHaveLength(0)
  view.unmount()
})
