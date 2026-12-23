// @vitest-environment jsdom
/** 使用隔离响应检查百分数口径、区间切换和读失败处理，不连接模拟账户。 */
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import PatternReview from '@/PatternReview.vue'

const result = {
  total: 11.33, stress: -2.45, trimmed: 3.6, drawdown: -20.1,
  win: 52.3, closed: 12, signals: 22, candidates: 1200,
}
const earlier = {
  flow: { ...result, total:-4.5 }, nr7: result, contraction: result, pullback: result,
}
const recent = {
  flow: result,
  nr7: { ...result, total:101.6 },
  contraction: { ...result, total:-3.7 },
  pullback: { ...result, total:0, closed:0, win:null },
}
const review = {
  revision:'community-44', end:'2026-12-17', segments:{ '2017':earlier, '2024':recent },
}

afterEach(() => vi.unstubAllGlobals())

test('四种方法按扣费百分数展示，切换区间、排序和关闭都不重新请求或写入账户', async () => {
  const fetch = vi.fn(async () => Response.json(review))
  vi.stubGlobal('fetch',fetch)
  const view = mount(PatternReview)
  expect(view.get('[role=status]').text()).toContain('正在读取')
  await flushPromises()
  expect(fetch).toHaveBeenCalledWith('/api/v1/flow/pattern-review', {})
  expect(view.get('dialog h2').text()).toBe('方法回测')
  expect(view.get('button[aria-pressed=true]').text()).toBe('2024–2026-12-17')
  expect(view.text()).toContain('22 个信号日 · 1,200 条入围记录')
  expect(view.text()).toContain('本计划采用逆势补位')
  expect(view.text()).toContain('4 万元')
  expect(view.text()).toContain('盘中模拟')
  const methods = () => view.findAll('[data-field="方法"]').map(cell => cell.text())
  expect(methods()).toEqual(['量价择强','七日窄幅','缩量蓄势','十日线回踩'])
  const initial = view.get('tbody tr')
  expect(initial.get('[data-field="累计净收益"]').text()).toBe('+11.33%')
  expect(initial.get('[data-field="最大回撤"]').text()).toBe('-20.10%')
  expect(initial.get('[data-field="平仓胜率"]').text()).toBe('52.30%')
  expect(initial.get('[data-field="压力净收益"]').text()).toBe('-2.45%')
  expect(initial.get('[data-field="去三笔净收益"]').text()).toBe('+3.60%')
  expect(initial.get('[data-field="平仓笔数"]').text()).toBe('12')
  expect(view.findAll('[data-field="平仓胜率"]')[3].text()).toBe('—')
  expect(view.get('[aria-label="方法回测分页"]').text()).toContain('共 4 条')
  await view.get('thead [aria-label="累计净收益，升序排列"]').trigger('click')
  expect(methods()).toEqual(['缩量蓄势','十日线回踩','量价择强','七日窄幅'])
  await view.get('thead [aria-label="累计净收益，降序排列"]').trigger('click')
  expect(methods()[0]).toBe('七日窄幅')
  await view.get('[aria-label="回测区间"] button').trigger('click')
  expect(view.get('button[aria-pressed=true]').text()).toBe('2017–2023')
  expect(view.get('table').text()).toContain('-4.50%')
  expect(view.get('table').text()).not.toContain('+101.60%')
  await view.get('[aria-label="关闭弹窗"]').trigger('click')
  expect(view.emitted('close')).toHaveLength(1)
  expect(fetch).toHaveBeenCalledTimes(1)
  view.unmount()
})

test('年初重启单列主策略风险，切到跨年对照后不混算，重新打开无需重复请求', async () => {
  const latest_year = {
    year:'2026', total:1.5, drawdown:-21.41, stress:-1.1, trimmed:-9.2, win:45, closed:20,
    payoff:1.12, fees:1567.8, top3_share:49.42, streak:3, streak_loss:3701.22,
  }
  const fetch = vi.fn(async () => Response.json({ ...review, latest_year }))
  vi.stubGlobal('fetch', fetch)
  const view = mount(PatternReview)
  await flushPromises()
  const summary = view.get('[aria-label="原量价年度回测"]')
  for (const value of ['+1.50%', '-21.41%', '45.00%', '1.12', '1,567.80 元', '-1.10%', '49.42%', '-9.20%', '-3,701.22 元']) {
    expect(summary.text()).toContain(value)
  }
  expect(view.find('table').exists()).toBe(false)
  const tabs = view.findAll('[aria-label="回测区间"] button')
  await tabs[2].trigger('click')
  expect(view.find('.risk').exists()).toBe(false)
  expect(view.get('table').text()).toContain('+11.33%')
  await tabs[0].trigger('click')
  expect(view.get('.risk').text()).toContain('连续亏损 3 笔')
  expect(fetch).toHaveBeenCalledTimes(1)
  view.unmount()
})

test('回测按当前账户起点显示月度目标、同池随机对照、机会去向和模拟卖出差异', async () => {
  const latest_year = {
    year:'2026', total:3.8, drawdown:-21.41, stress:-1.1, trimmed:-9.2, win:45, closed:20,
    payoff:1.12, fees:1567.8, top3_share:49.42, streak:3, streak_loss:3701.22,
  }
  const year = {
    months:11, hits:0, positive:4, month_median:-0.33, worst_month:-11.46,
    ahead:174, trials:1000, random_median:25.73, opportunities:34, captured:3,
    occupied:16, free_rank_miss:15, free_unfilled_hit:0, locked_exits:1, locked_net:9700.47,
  }
  const diagnostics = { '2026':year, '2024':{ ...year, months:35, ahead:902, locked_exits:0 } }
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ ...review, diagnostics, latest_year })))
  const view = mount(PatternReview)
  await flushPromises()
  const audit = () => view.get('.audit').text()
  for (const item of ['0 / 11 个完整月', '-0.33%', '174 / 1,000 组', '+25.73%', '3 / 34 天', '16 天已有持仓', '9,700.47 元']) {
    expect(audit()).toContain(item)
  }
  const tabs = view.findAll('[aria-label="回测区间"] button')
  await tabs[2].trigger('click')
  expect(audit()).toContain('0 / 35 个完整月')
  expect(audit()).toContain('902 / 1,000 组')
  expect(audit()).not.toContain('一字涨停')
  await tabs[1].trigger('click')
  expect(view.find('.audit').exists()).toBe(false)
  expect(view.find('table').exists()).toBe(true)
  view.unmount()
})

test('只在查看前瞻时请求新交易日，旧回测结果和前瞻验证不混排', async () => {
  const fetch = vi.fn(async (url:string) => Response.json(url.endsWith('/forward')
    ? { state:'waiting', after:'2026-12-18', reason:'等待前瞻行情' } : review))
  vi.stubGlobal('fetch', fetch)
  const view = mount(PatternReview)
  await flushPromises()
  expect(fetch).toHaveBeenCalledTimes(1)
  const tabs = view.findAll('[aria-label="回测区间"] button')
  await tabs.find(t => t.text() === '前瞻验证')!.trigger('click')
  await flushPromises()
  expect(fetch).toHaveBeenCalledWith('/api/v1/flow/forward', {})
  expect(view.find('table').exists()).toBe(false)
  expect(view.text()).not.toContain('101.60%')
  await tabs[0].trigger('click')
  expect(view.get('table').text()).toContain('-4.50%')
  view.unmount()
})

test('回测摘要缺失、接口异常或分段不全时不显示误导性数值，可以重新读取', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(null))
    .mockRejectedValueOnce(new Error('读取失败'))
    .mockResolvedValueOnce(Response.json({ ...review, segments:{ '2017':earlier } }))
    .mockResolvedValueOnce(Response.json(review))
  vi.stubGlobal('fetch',fetch)
  const view = mount(PatternReview)
  await flushPromises()
  expect(view.get('[role=status]').text()).toContain('暂无已核验')
  for (let i = 0; i < 2; i++) {
    await view.get('.unavailable button').trigger('click')
    await flushPromises()
    expect(view.get('[role=alert]').text()).toContain('读取失败')
    expect(view.find('table').exists()).toBe(false)
  }
  await view.get('.unavailable button').trigger('click')
  await flushPromises()
  expect(view.find('[role=alert]').exists()).toBe(false)
  expect(view.findAll('tbody tr')).toHaveLength(4)
  expect(fetch).toHaveBeenCalledTimes(4)
  view.unmount()
})

test('直达收益目标，按独立本金切换，未完周不计达标，完整周保留持平', async () => {
  function sample(nav:number) {
    return {
      summary:{ total:(nav-40000)/400, win:51, closed:100, remaining:0, drawdown:-8, months:1, hits:1, trimmed:-3 },
      annual:45, days:242, week_hits:1, week_count:2, full:1, daily2:0, daily5:0,
      years:[['2026-01-05','2026-12-17',242,nav]],
      months:[['2026-01-05','2026-01-30',20,56000],['2026-12-01','2026-12-17',13,nav]],
      weeks:[['2026-11-30','2026-12-04',5,40000],['2026-12-07','2026-12-11',5,56000],
        ['2026-12-14','2026-12-17',4,nav]],
    }
  }
  const methods = { base:sample(62000), learned:{...sample(84000),forced_flat_weeks:1}, joint:sample(57000) }
  const goals = { '2019':methods, '2024':{ ...methods, joint:sample(63000) } }
  const fetch = vi.fn(async () => Response.json({ ...review, goals }))
  vi.stubGlobal('fetch', fetch)
  const view = mount(PatternReview,{ props:{openGoals:true} })
  await flushPromises()
  const panel = view.get('[aria-label="连续账户收益目标"]')
  expect(panel.text()).toContain('84,000.00')
  expect(panel.text()).toContain('1 周只能空仓')
  expect(panel.text()).toContain('持平 1 周')
  expect(panel.text()).toContain('1 / 2 周')
  expect(panel.text()).not.toContain('距 60% 差 15.00 个百分点')
  expect(panel.text()).toContain('年度收益仅作统计')
  expect(panel.text()).toContain('距 60% 差 9.00 个百分点')
  await panel.findAll('[aria-label="收益明细"] button')[2].trigger('click')
  expect(panel.findAll('[data-field="结果"]').map(el=>el.text())).toEqual(['未结束','达标','未达标'])
  expect(panel.get('[data-field="净收益"]').text()).toBe('+50.00%')
  await panel.findAll('[aria-label="收益方法"] button')[2].trigger('click')
  expect(panel.text()).toContain('57,000.00')
  expect(panel.text()).not.toContain('只能空仓')
  await panel.findAll('[aria-label="账户起点"] button')[1].trigger('click')
  expect(panel.text()).toContain('63,000.00')
  await panel.findAll('[aria-label="收益明细"] button')[1].trigger('click')
  expect(panel.get('[data-field="期间"]').text()).toBe('2026-12')
  expect(fetch).toHaveBeenCalledTimes(1)
  view.unmount()
})

const strengthAccount = {
  total:12.34, stress:6.25, trimmed:-3.72, win:56.25, drawdown:-24.3,
  closed:16, remaining:0, accelerated:3, hits:2, months:35,
}
const strength = {
  '2019': {
    base:{ ...strengthAccount, total:-3.5, months:60 },
    strong:{ ...strengthAccount, total:-8.9, months:60 },
    learned:{ ...strengthAccount, total:21.25, months:60 },
  },
  '2024': {
    base:strengthAccount,
    strong:{ ...strengthAccount, total:3.9 },
    learned:{ ...strengthAccount, total:7.5, remaining:1, realized:2200, floating:800,
      trimmed_realized:-2000, trimmed_floating:512, top3:4000 },
  },
  '2026': {
    base:{ ...strengthAccount, total:2.23, months:11 },
    strong:{ ...strengthAccount, total:4.54, months:11 },
    learned:{ ...strengthAccount, total:0, win:null, closed:0, accelerated:0, hits:0, months:11 },
  },
}

test('强势回测单独显示三组同口径指标，默认跨年，可按区间切换且不切换任何模拟策略', async () => {
  const fetch = vi.fn(async () => Response.json({ ...review, strength }))
  vi.stubGlobal('fetch', fetch)
  const view = mount(PatternReview)
  await flushPromises()
  const tabs = view.findAll('[aria-label="回测区间"] button')
  const strongTab = tabs.find(tab=>tab.text()==='强势回测')!
  expect(strongTab.attributes('aria-pressed')).toBe('false')
  await strongTab.trigger('click')
  const content = view.get('[aria-label="强势回测对照"]')
  const periods = content.findAll('[aria-label="强势回测区间"] button')
  expect(periods[1].attributes('aria-pressed')).toBe('true')
  expect(content.text()).toContain('2024 年初至 2026-12-17')
  expect(content.text()).toContain('逆势补位按季度选择强市排序方法')
  const breakdown = content.get('[aria-label="强中择优盈亏拆分"]')
  expect(breakdown.text()).toContain('+3,000.00')
  expect(breakdown.text()).toContain('-1,488.00')
  expect(breakdown.text()).toContain('+4,000.00')
  expect(content.text()).toContain('4 万元单仓')
  expect(content.text()).toContain('隔季不买')
  expect(content.text()).toContain('估算涨跌停')
  expect(content.text()).toContain('月净收益达到 30%')
  expect(content.text()).toContain('三个交易日内')
  expect(view.find('.audit').exists()).toBe(false)
  expect(view.find('.notes').exists()).toBe(false)
  expect(content.findAll('td[data-field="方法"] b')
    .map(b=>b.text())).toEqual(['原量价','强势蓄势','强中择优'])
  const cells = () => content.get('tbody tr').findAll('td').map(cell=>cell.text())
  expect(cells()).toEqual(['原量价','+12.34%','56.25%','-24.30%','+6.25%','-3.72%','16','3','2 / 35'])
  expect(content.text()).toContain('持仓 1 笔')
  expect(content.get('[aria-label="强势回测分页"]').text()).toContain('共 3 条')
  await periods[0].trigger('click')
  expect(cells()[1]).toBe('-3.50%')
  expect(content.find('[aria-label="强中择优盈亏拆分"]').exists()).toBe(false)
  expect(cells().at(-1)).toBe('2 / 60')
  await periods[2].trigger('click')
  expect(content.text()).toContain('区间重叠')
  expect(content.findAll('[data-field="平仓胜率"]')[2].text()).toBe('—')
  expect(cells().at(-1)).toBe('2 / 11')
  await content.get('thead [aria-label="累计净收益，升序排列"]').trigger('click')
  expect(cells()[0]).toBe('强中择优')
  await tabs[0].trigger('click')
  expect(view.find('.strength').exists()).toBe(false)
  expect(view.findAll('tbody tr')).toHaveLength(4)
  expect(fetch).toHaveBeenCalledTimes(1)
  view.unmount()
})

test('强势报告缺失或不完整时不显示额外入口，保留形态回测和前瞻', async () => {
  for (const data of [undefined, null, {}, { ...strength, '2019':{} },
    { ...strength, '2026':{ ...strength['2026'], base:{...strengthAccount, trimmed:undefined} } }]) {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ ...review, strength:data })))
    const view = mount(PatternReview)
    await flushPromises()
    expect(view.get('[aria-label="回测区间"]').text()).not.toContain('强势回测')
    expect(view.get('[aria-label="回测区间"]').text()).toContain('前瞻验证')
    expect(view.findAll('tbody tr')).toHaveLength(4)
    view.unmount()
  }
})
