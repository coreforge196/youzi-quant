// @vitest-environment jsdom
import { mount,flushPromises } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import ModelReport from '@/ModelReport.vue'

test('启动轮动分开核对账户、退出原因、双模型预测与训练标签',async()=>{
  const summary={start:'2026-12-07',end:'2026-12-17',balance:39000,total:-2.5,win:0,closed:1,drawdown:-3}
  const weekly={target:40,count:1,hits:0,positive:0,median:-2.5,weeks:[]}
  const trade={signal:'2026-12-07',code:'600001',entry:'2026-12-08',trigger:'2026-12-09',
    exit:'2026-12-10',risk:3,at_open:true,reason:'止损',profit:-1000,net:-15}
  const rotation={capital:40000,days:[summary.end],features:['缩量比'],total:1,leaders:1,confirmed:0,coverage:0,
    daily:{day:summary.end,train:400,last_label:'2026-12-15',rounds:70,selected:0,horizons:[{hold:3,train:230,selected:1}]},
    technical:{first:'2010-02-01',last:summary.end,total:5600,valid:5450,features:['K','D','J'],
      folds:[{start:'2026-10-01',train:3100,short:500,last_label:'2026-09-30',test:10}]},
    candidates:[{indicators:{k:70,d:60,j:90,dif:0.011,dea:0.014,macd:-0.006},technical:0.72,direction:0.145,joint:false,code:'600001',price:5,pressure:5.1,ratio:0.7,model:1,basic:0.2,selected:true,
      factor:'缩量比',contribution:-0.05,daily_model:1,daily_basic:-1,short3:1.27,consensus:false},
      {code:'600002',indicators:null,price:6,pressure:6.1,ratio:0.6}],
    topics:[{name:'智能汽车',rank:2,mean:1,share:70,excess:2,state:'转强',evidence:null}],
    folds:[{start:'2026-10-01',train:500,last_label:'2026-09-30',test:10,selected:0}],
    results:[false,true].map(stress=>({...summary,stress,weekly,history:summary,strategy:'启动形态',
      annual:-2,forward:null,exit_rows:[trade],exits:{止损:1},balance:stress?38990:39000}))}
  const period={...summary,without_best:10}
  const focus={key:'shape',strategy:'启动形态',normal:period,stress:period,points:2}
  const selection={focus,audit:[focus],eligible:1,start:'2024-01-02',end:'2025-12-31',picks:[],
    window:{day:summary.end,train:321,last_label:'2026-12-16'}}
  const results=rotation.results.map(r=>({...r,yearly:[summary]}))
  const report={created:'2026-12-18T09:00:00',full:{rotation:{...rotation,selection,results},account:rotation}}
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({report,observations:[]})))
  const view=mount(ModelReport,{props:{status:{jobs:[],latest:null},running:false}})
  const click=(label:string)=>view.findAll('button').find(b=>b.text()===label)!.trigger('click')
  try {
    await flushPromises()
    await view.get('select[aria-label="选择研究报告"]').setValue('rotation')
    expect(view.find('[aria-label="逐日模型候选"]').exists()).toBe(false)
    expect(view.find('[aria-label="账户方案对比"]').exists()).toBe(false)
    expect(view.get('[aria-label="历史策略优选"]').text()).toContain('无符合条件的股票')
    expect(view.get('a[href="#models?model=shape"]').text()).toContain('对照账户')
    await click('查看筛选过程')
    expect(view.get('[aria-label="选择期压力测试"]').text()).toContain('10.00 元')
    await click('收盘信号')
    const changeSignal = (name:string) => view.get('select[aria-label="收盘研究内容"]').setValue(name)
    await changeSignal('五日到期')
    expect(view.text()).toContain('321 笔已退出样本')
    await changeSignal('逐日双模型')
    expect(view.get('[aria-label="逐日模型候选"]').text()).toContain('未入组')
    expect(view.get('[aria-label="逐日模型候选"]').text()).toContain('+1.27%')
    expect(view.text()).toContain('3 日情绪题材模型训练 230 笔')
    await click('账户回测')
    expect(view.get('[aria-label="账户方案对比"]').text()).toContain('39,000.00')
    expect(view.text()).toContain('向前观察等待')
    await click('压力费用')
    expect(view.get('.headline').text()).toContain('38,990.00')
    await click('退出明细')
    expect(view.get('[aria-label="账户退出明细"]').text()).toContain('止损')
    expect(view.get('a[href="#models"]').text()).toContain('模型对照')
    await click('收盘信号')
    await changeSignal('历史指标')
    const indicators=view.get('[aria-label="历史指标与模型评分"] tbody')
    expect(indicators.get('td[data-field="MACD柱"]').text()).toBe('-0.0060')
    expect(indicators.get('td[data-field="方向分"]').text()).toBe('0.145')
    expect(indicators.get('td[data-field="双指标五日净收益预估"]').text()).toBe('+0.72%')
    expect(indicators.get('tr:nth-child(2) td[data-field="K"]').text()).toBe('—')
    expect(view.get('[aria-label="扩展历史分季训练"] td[data-field="新增样本"]').text()).toBe('2600')
    await changeSignal('季度模型')
    expect(view.get('[aria-label="启动前候选"]').text()).toContain('-0.050')
    await changeSignal('题材轮动')
    expect(view.get('[aria-label="题材强度排名"]').text()).toContain('无佐证')
    await changeSignal('分季训练')
    expect(view.get('[aria-label="启动前分季训练"]').text()).toContain('2026-09-30')
  } finally {view.unmount();vi.unstubAllGlobals()}
})

test('零交易胜率留空，压力费用可切换，打开页面只读取结果',async()=>{
  const report={capital:40000,start:'2024-01-02',end:'2026-09-24',created:'2026-12-17T15:00:00',
    folds:[{year:'2026',test:10,passed:0}],features:['收盘价'],
    results:[true,false].map(stress=>({strategy:'模型筛选',stress,annual:stress?-3:1,win:40,total:1,drawdown:-10,
      yearly:[{year:'2026',win:null,total:0,closed:0,drawdown:0}]}))}
  const request=vi.fn(async()=>Response.json({report,observations:[]}))
  vi.stubGlobal('fetch',request)
  try {
    const view=mount(ModelReport,{props:{status:{jobs:[],latest:null},running:false}})
    await flushPromises()
    expect(request).toHaveBeenCalledTimes(1)
    expect(view.find('[aria-label="逐年滚动验证"]').exists()).toBe(false)
    await view.findAll('button').find(button=>button.text()==='逐年验证')!.trigger('click')
    expect(view.get('[aria-label="逐年滚动验证"] tbody').text()).toContain('—')
    expect(view.get('.target').text()).toContain('旧报告未核验周月目标')
    await view.findAll('button').find(button=>button.text()==='压力费用')!.trigger('click')
    expect(view.get('.target').text()).toContain('-3.00%')
    await view.get('button.primary').trigger('click')
    expect(view.emitted('train')).toHaveLength(1)
    view.unmount()
  } finally {vi.unstubAllGlobals()}
})
