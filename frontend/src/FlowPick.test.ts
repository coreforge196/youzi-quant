// @vitest-environment jsdom
/** 测试响应只验证交互和空仓保护，不计入行情或模型结果。 */
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import FlowPick from '@/FlowPick.vue'
import type { FlowSignal, FlowCandidate, PatternKey, PatternEvidence } from '@/flow'
import type { Status } from '@/market'

const status: Status = { latest: null, jobs: [], discovery_enabled: true }
const report: FlowSignal = {
  model: 'flow', day: '2026-12-16', quarter: '2026Q4', trained_through: '2026-09-28',
  breadth: .5342, candidates: 12, eligible: 5, ready: true, reason: '', accounts: [4],
  pick: { code: '600001', name: '测试甲', price: 4.21, score: .0321, growth: .22, reason: '趋势达标，量价排名第 1 / 5' }
}

const items: FlowCandidate[] = Array.from({ length: report.candidates }, (_, i) => ({
  code: String(600001 + i), name: i === 0 ? '测试甲' : '候选' + (i + 1),
  price: 4.21, change: .015, sector: .68, trend: i < 5,
  checks: i < 5 ? [true, true, true, false] : null,
  change5: -.018, multiple: .82, ma20: .02, peak: -.03,
  score: .0321 - i / 1000, growth: .22, rank: i < 5 ? i + 1 : null,
  state: i < 5 ? 'eligible' : 'filtered', reason: i < 5 ? '条件通过' : '未满足趋势'
}))
const pool = { day: report.day, ready: true, omitted: 0, reason: '', items }

afterEach(() => vi.unstubAllGlobals())

test('暂停补位时按实际行业门槛展示试算，缺失结果不能当成零通过', async () => {
  const rows = items.map((row, i) => ({
    ...row, state: i === 0 ? 'watch' : 'filtered', rank: null, score: null, growth: null,
    sector_stage: i === 0 ? 'paused' : 'outside', review_positive: i === 0 ? false : null
  }))
  const data = {
    ...report, strategy: 'fill', branch: 'sector', breadth: .2335, eligible: 0, pick: null,
    ranking: [], daily: items.slice(0, 5), reason: '主板上涨不足 30%，暂停补位'
  }
  const result = { ...pool, items: rows, sector_floor: .65, sector_paused: true, waves: {ready:true,items:[]} }
  vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url.endsWith('/candidates') ? result : data)))
  const view = mount(FlowPick, {props:{status}})
  await flushPromises()
  const summary = view.get('.decision')
  expect(summary.text()).toContain('正式入选 0 只，5 只候选仅供观察')
  expect(summary.text()).toContain('趋势达标 5 只，其中行业上涨占比达到 65% 的有 1 只')
  expect(summary.text()).toContain('同时为正的有 0 只')
  expect(summary.get('.funnel a').attributes('href')).toBe('#quotes?code=600001&day=2026-12-16')
  rows[0].review_positive = null
  await view.get('[aria-label="刷新逆势补位"]').trigger('click')
  await flushPromises()
  expect(summary.text()).toContain('试算暂不可用')
  expect(summary.text()).not.toContain('同时为正的有 0 只')
  view.unmount()
})

test('弱市观察按试算顺序独立展示，搜索不影响正式榜和每日名单', async () => {
  const rows = items.map((row, i) => ({
    ...row, state: 'filtered', rank: null, score: null, growth: null, sector_stage: 'outside',
    weak_watch: i < 2 ? { location: .75, up_amount_share: .63, position: 2 - i } : null,
    review_positive: i === 0 ? null : false
  }))
  const data = {
    ...report, strategy:'fill', branch:'sector', breadth:.22, eligible:0, pick:null,
    ranking:[], daily:items.slice(0, 5), reason:'主板上涨不足 30%，暂停补位'
  }
  const result = { ...pool, items:rows, sector_floor:.65, sector_paused:true, waves:{ready:true,items:[]} }
  vi.stubGlobal('fetch', vi.fn(async (url:string) => Response.json(url.endsWith('/candidates') ? result : data)))
  const view = mount(FlowPick, {props:{status}})
  await flushPromises()
  expect(view.get('.decision').text()).toContain('2 只符合逆势量价条件')
  const tabs = view.findAll('[aria-label="推荐范围"] button')
  await tabs.find(tab => tab.text().includes('弱市观察'))!.trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(2)
  expect(view.get('tbody a').attributes('href')).toBe('#quotes?code=600002&day=2026-12-16')
  expect(view.get('tbody').text()).toContain('未同时为正')
  expect(view.get('tbody').text()).toContain('暂不可用')
  expect(view.get('tbody').text()).toContain('63.0%')
  expect(view.get('tbody').text()).not.toContain('首名核验')
  await view.get('[aria-label="搜索推荐"]').setValue('600001')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  await tabs[0].trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(5)
  view.unmount()
})

test('正式空榜时默认展示每日推荐，搜索不改变排名，明细冲突撤下', async()=>{
  const rows=items.map(row=>({...row,state:'filtered',rank:null}))
  const daily=items.slice(0,5).map(row=>({...row,reason:'相对领先'}))
  const data={...report,strategy:'fill',eligible:0,pick:null,ranking:[],daily,reason:'当日行业不足'}
  const result={...pool,items:rows,waves:{ready:true,items:[]}}
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>Response.json(url.endsWith('/candidates')?result:data)))
  const view=mount(FlowPick,{props:{status}})
  await flushPromises()
  expect(view.get('[aria-label="推荐范围"] [aria-pressed="true"]').text()).toContain('每日推荐')
  expect(view.findAll('tbody tr')).toHaveLength(5)
  expect(view.text()).toContain('本轮不自动买入')
  await view.get('[aria-label="搜索推荐"]').setValue('600004')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  expect(view.get('tbody tr').text()).toContain('候选4')
  daily[0].price=9
  await view.get('[aria-label="刷新逆势补位"]').trigger('click')
  await flushPromises()
  expect(view.text()).not.toContain('测试甲')
  expect(view.find('tbody').exists()).toBe(false)
  view.unmount()
})

test('逆势补位展示核验日、原因与计划，个股链接保留信号日，普通任务轮询不重复评分', async () => {
  const fetch = vi.fn(async (url: string) => Response.json(url.endsWith('/candidates') ? pool : report))
  vi.stubGlobal('fetch', fetch)
  const view = mount(FlowPick, { props: { status } })
  await flushPromises()
  expect(fetch).toHaveBeenCalledWith('/api/v1/flow', {})
  expect(view.text()).toContain('2026-12-16 收盘')
  expect(view.text()).toContain('测试甲')
  expect(view.text()).toContain('4.21 元')
  expect(view.text()).toContain('下一交易日')
  expect(view.text()).toContain(report.pick!.reason)
  expect(view.get('a[href^="#quotes"]').attributes('href')).toBe('#quotes?code=600001&day=2026-12-16')
  expect(view.get('a[href="#tasks"]').text()).toContain('模拟计划')
  await view.get('button[aria-expanded]').trigger('click')
  expect(view.text()).toContain('53.42%')
  expect(view.text()).toContain('共 5 只入选')
  expect(view.get('dialog').text()).toContain('2026Q4')
  await view.get('dialog').trigger('cancel')
  expect(view.find('dialog').exists()).toBe(false)
  expect(view.findAll('.symbol')).toHaveLength(10)
  const filters = view.findAll('[aria-label="筛选结果"] button')
  await filters[1].trigger('click')
  expect(view.findAll('.symbol')).toHaveLength(5)
  expect(view.findAll('.symbol')[4].attributes('href')).toBe('#quotes?code=600005&day=2026-12-16')
  await filters[3].trigger('click')
  expect(view.findAll('.symbol')).toHaveLength(7)
  expect(view.text()).toContain('未满足趋势')
  expect(view.get('a[href="#paper?account=4"]').text()).toContain('账户 4')
  await view.setProps({ status: { ...status, discovery_enabled: false } })
  expect(view.text()).toContain('计划已暂停')
  const job = { id: 7, kind: 'increment', state: 'running', started: '', message: '' } as const
  await view.setProps({ status: { ...status, jobs: [job] } })
  expect(fetch).toHaveBeenCalledTimes(2)
  await view.setProps({ status: { ...status, jobs: [{ ...job, state: 'success' }] } })
  await flushPromises()
  expect(fetch).toHaveBeenCalledTimes(4)
  view.unmount()
})

test('页面重挂共用评分请求，空仓显示原因，核验未通过和请求失败会撤下旧首名并可重试', async () => {
  let resolve!: (response: Response) => void
  const first = new Promise<Response>(done => { resolve = done })
  const fetch = vi.fn().mockReturnValueOnce(first)
    .mockResolvedValueOnce(Response.json(pool))
    .mockResolvedValueOnce(Response.json({ ...report, ready: false, reason: '日线已过期' }))
    .mockRejectedValueOnce(new Error('网络错误'))
    .mockResolvedValueOnce(Response.json({ ...report, pick: null, eligible: 0, candidates: 0, reason: '主板上涨未过半' }))
    .mockResolvedValueOnce(Response.json({ ...pool, items: [] }))
  vi.stubGlobal('fetch', fetch)
  const initial = mount(FlowPick, { props: { status } })
  await initial.vm.$nextTick()
  expect(initial.text()).toContain('正在核验')
  initial.unmount()
  const view = mount(FlowPick, { props: { status } })
  await view.vm.$nextTick()
  const refresh = () => view.get('[aria-label="刷新逆势补位"]')
  expect(refresh().attributes('disabled')).toBeDefined()
  expect(fetch).toHaveBeenCalledTimes(1)
  resolve(Response.json(report))
  await flushPromises()
  expect(view.text()).toContain('测试甲')
  await refresh().trigger('click')
  await flushPromises()
  expect(view.text()).toContain('日线已过期')
  expect(view.text()).not.toContain('测试甲')
  expect(view.find('a[href^="#quotes?code="]').exists()).toBe(false)
  await refresh().trigger('click')
  await flushPromises()
  expect(view.get('[role="alert"]').text()).toContain('重试')
  await refresh().trigger('click')
  await flushPromises()
  expect(view.text()).toContain('本次无入选')
  expect(view.text()).toContain('主板上涨未过半')
  expect(view.find('a[href^="#quotes?code="]').exists()).toBe(false)
  expect(fetch).toHaveBeenCalledTimes(6)
  view.unmount()
})

test('弱市仍可搜索全部观察股，观察不触发模拟买入，异日明细不混入当前信号', async () => {
  const weak = { ...report, pick: null, eligible: 0, breadth: .35, reason: '主板上涨占比未过半' }
  const rows = items.map(row => row.state === 'eligible' ? { ...row, state: 'watch' } : row)
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(weak))
    .mockResolvedValueOnce(Response.json({ ...pool, items: rows }))
    .mockResolvedValueOnce(Response.json(weak))
    .mockResolvedValueOnce(Response.json({ ...pool, day: '2026-12-15' }))
  vi.stubGlobal('fetch', fetch)
  const view = mount(FlowPick, { props: { status } })
  await flushPromises()
  expect(view.text()).toContain('5 只可观察，暂无买入信号')
  expect(view.text()).toContain('不会触发买入')
  expect(view.text()).toContain('行业和趋势通过 5 只')
  await view.get('[aria-label="搜索量价候选"]').setValue('600012')
  expect(view.get('.symbol').text()).toContain('候选12')
  await view.get('[aria-label="搜索量价候选"]').setValue('测试甲')
  expect(view.findAll('.symbol')).toHaveLength(1)
  expect(view.get('.symbol').text()).toContain('600001')
  await view.get('.chart-link').trigger('click')
  expect(view.get('dialog').text()).toContain('只供观察')
  expect(view.get('dialog').text()).toContain('满足 3 项')
  expect(view.get('dialog').text()).toContain('0.82 倍')
  expect(view.get('dialog .dialog-footer a').attributes('href')).toBe('#quotes?code=600001&day=2026-12-16')
  await view.get('dialog [aria-label="关闭弹窗"]').trigger('click')
  expect(view.find('dialog').exists()).toBe(false)
  expect(view.findAll('.symbol')).toHaveLength(1)
  await view.get('[aria-label="刷新逆势补位"]').trigger('click')
  await flushPromises()
  expect(view.get('[role="alert"]').text()).toContain('日期或数量不一致')
  expect(view.find('.pool').exists()).toBe(false)
  view.unmount()
})

function readings(...matched: PatternKey[]): PatternEvidence {
  return {
    matched,
    width: .18,
    previous_min: matched.includes('nr7') ? .21 : .18,
    ranges: [.131, .0875, .041],
    dry: matched.includes('contraction') ? .875 : 1.01,
    ma10: 4.203,
    prior_ma10: 4.191,
    low: matched.includes('pullback') ? 4.20 : 4.21,
    prior_close: 4.25,
  }
}

test('形态筛选支持多重命中与分组联动，保留原有排名、分页、搜索和模拟首名', async () => {
  const evidence = [undefined, readings('nr7', 'contraction'), readings('pullback'),
    readings('nr7'), readings(), readings('nr7', 'pullback')]
  const rows = items.map((row, i) => ({ ...row, patterns:evidence[i] }))
  const fetch = vi.fn(async (url:string) => Response.json(url.endsWith('/candidates') ? { ...pool, items:rows } : report))
  vi.stubGlobal('fetch', fetch)
  const view = mount(FlowPick, { props:{ status } })
  await flushPromises()
  const filters = view.findAll('[aria-label="筛选结果"] button')
  const search = view.get('[aria-label="搜索量价候选"]')
  const codes = () => view.findAll('.symbol small').map(cell => cell.text())
  const pattern = view.get('select[aria-label="筛选形态"]')
  expect(pattern.findAll('option').map(option => option.text())).toEqual([
    '全部形态', '七日窄幅 · 3', '缩量蓄势 · 1', '十日线回踩 · 2'
  ])
  expect(filters.map(button => button.get('span').text())).toEqual(['12','5','0','7'])
  expect(codes()).toEqual(items.slice(0,10).map(row => row.code))
  const second = view.findAll('tbody tr')[1]
  expect(second.get('[data-field="排名"]').text()).toBe('2')
  expect(second.get('[data-field="量价与筛选"]').text()).toContain('条件通过')
  expect(second.get('.pattern-line').text()).toContain('形态因子 · 七日窄幅、缩量蓄势')
  expect(view.findAll('tbody tr')[4].find('.pattern-line').exists()).toBe(false)
  await view.get('[aria-label="下一页"]').trigger('click')
  expect(codes()).toEqual(['600011','600012'])
  await pattern.setValue('nr7')
  expect(codes()).toEqual(['600002','600004','600006'])
  expect(view.get('[data-field="排名"]').text()).toBe('2')
  await filters[1].trigger('click')
  expect(codes()).toEqual(['600002','600004'])
  await pattern.setValue('contraction')
  expect(codes()).toEqual(['600002'])
  await pattern.setValue('all')
  expect(codes()).toEqual(items.slice(0,5).map(row => row.code))
  await view.get('thead button').trigger('click')
  await view.get('thead button').trigger('click')
  expect(codes()).toEqual(items.slice(0,5).reverse().map(row => row.code))
  await search.setValue('600006')
  expect(view.get('.pool').text()).toContain('没有匹配的股票')
  await filters[3].trigger('click')
  expect(codes()).toEqual(['600006'])
  expect(view.get('[data-field="结果"]').text()).toBe('未通过')
  expect(view.get('.pattern-line').text()).toContain('十日线回踩')
  expect(view.get('.flow-pick').text()).toContain('测试甲')
  expect(fetch).toHaveBeenCalledTimes(2)
  view.unmount()
})

test('个股弹窗按原始形态标记展示规则与数值，保留当日股票链接，缺失不当作未满足', async () => {
  const exact = { ...readings('contraction'), dry:.9999932, ranges:[.121001,.121,.11998] }
  const rows = items.map((row, i) => {
    if (i === 1) return { ...row, patterns:readings('nr7', 'contraction') }
    if (i === 2) return { ...row, patterns:exact }
    return row
  })
  const fetch = vi.fn(async (url:string) => Response.json(url.endsWith('/candidates') ? { ...pool, items:rows } : report))
  vi.stubGlobal('fetch', fetch)
  const view = mount(FlowPick, { props:{ status } })
  await flushPromises()
  await view.get('[aria-label="分析候选2"]').trigger('click')
  const tab = (label:string) => view.findAll('dialog [aria-label="个股分析视图"] button')
    .find(button => button.text() === label)!
  expect(tab('选股依据').attributes('aria-pressed')).toBe('true')
  expect(view.get('dialog').text()).toContain('满足 3 项')
  await tab('评分因子').trigger('click')
  expect(tab('评分因子').attributes('aria-pressed')).toBe('true')
  expect(view.find('dialog .attribution').exists()).toBe(true)
  await tab('形态因子').trigger('click')
  const dialog = view.get('dialog')
  expect(dialog.text()).toContain('量价第 2 名')
  expect(dialog.text()).toContain('不单独生成买单，也不改变当前排名')
  expect(dialog.findAll('article h3').map(t => t.text())).toEqual(['七日窄幅','缩量蓄势','十日线回踩'])
  expect(dialog.findAll('article strong').map(t => t.text())).toEqual(['满足','满足','未满足'])
  const [width, dry, pullback] = dialog.findAll('article')
  expect(width.text()).toContain('0.18 元')
  expect(width.text()).toContain('0.21 元')
  expect(dry.text()).toContain('13.10% → 8.75% → 4.10%')
  expect(dry.text()).toContain('0.875 倍')
  expect(dry.text()).toContain('0.82 倍')
  expect(pullback.text()).toContain('4.191 元')
  expect(pullback.text()).toContain('4.203 元')
  expect(pullback.text()).toContain('4.25 元')
  expect(pullback.text()).toContain('4.21 元')
  expect(dialog.findAll<HTMLAnchorElement>('article a').map(a => a.element.hostname))
    .toEqual(['chartschool.stockcharts.com','traderlion.com','m.tgb.cn'])
  expect(dialog.get('.dialog-footer a').attributes('href')).toBe('#quotes?code=600002&day=2026-12-16')
  await tab('选股依据').trigger('click')
  expect(dialog.text()).toContain('趋势确认')
  await dialog.trigger('cancel')
  await view.get('[aria-label="分析候选3"]').trigger('click')
  await tab('形态因子').trigger('click')
  expect(view.get('dialog').text()).toContain('12.10010% → 12.10000% → 11.99800%')
  expect(view.get('dialog').text()).toContain('0.99999320 倍')
  await view.get('dialog').trigger('cancel')
  await view.get('[aria-label="分析测试甲"]').trigger('click')
  await tab('形态因子').trigger('click')
  expect(view.get('dialog').text()).toContain('缺少形态数据')
  expect(view.get('dialog').text()).not.toContain('未满足')
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(fetch.mock.calls[2][0]).toBe('/api/v1/outlook/600002/2026-12-16')
  view.unmount()
})

test('剔除风险股票后仍展示其他候选，首名冲突时禁止混用', async () => {
  const subset = { ...pool, items: items.slice(0, 10), omitted: 2 }
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(report))
    .mockResolvedValueOnce(Response.json(subset))
    .mockResolvedValueOnce(Response.json(report))
    .mockResolvedValueOnce(Response.json({ ...subset, items: [...subset.items].reverse() }))
  vi.stubGlobal('fetch', fetch)
  const view = mount(FlowPick, { props: { status } })
  await flushPromises()
  expect(view.findAll('.symbol')).toHaveLength(10)
  expect(view.text()).toContain('排除风险或非在市等 2 只')
  await view.get('[aria-label="刷新逆势补位"]').trigger('click')
  await flushPromises()
  expect(view.get('[role="alert"]').text()).toContain('首名不一致')
  expect(view.find('.pool').exists()).toBe(false)
  view.unmount()
})

test('逆势补位优先展示真实模拟首名，不能用另一只强势观察股覆盖', async () => {
  const rows = items.map((row,i) => ({...row, strength:strength(i!==0)}))
  const current = {...report, strategy:'fill', branch:'sector', breadth:.38,
    pick:{...report.pick!,reason:'行业补位，周月扣费净增长预测均为正'}}
  vi.stubGlobal('fetch',vi.fn(async (url:string)=>Response.json(url.endsWith('/candidates')?{...pool,items:rows}:current)))
  const view = mount(FlowPick,{props:{status}})
  await flushPromises()
  expect(view.get('.outcome').text()).toContain('测试甲')
  expect(view.get('.outcome').text()).toContain('周月扣费净增长预测均为正')
  expect(view.get('.outcome').text()).not.toContain('强势首名')
  expect(view.get('[aria-label="筛选结果"] [aria-pressed="true"]').text()).toContain('正式入选')
  expect(view.get('.scale').text()).toContain('行业补位')
  view.unmount()
})

/** 仅用于验证强势筛选与原量价次序的交互，不代表真实股票。 */
function strength(matched: boolean) {
  return {
    matched, active_days:3, burst_days:2, amount5:1.35, distance:.0567, return20:.113,
    industry_rank:matched ? 2 : null, industry_size:matched ? 9 : 4,
    failed:matched ? [] : ['可比同行不足 6 只'],
  }
}

test('默认只展示强势，保留原名次、模拟首名、未通过原因和证据，并能搜索、翻页、按形态过滤', async () => {
  const rows = items.map((row,i) => ({ ...row, strength:strength(i!==0), patterns:i===8 ? readings('nr7') : readings() }))
  vi.stubGlobal('fetch', vi.fn(async (url:string) => Response.json(url.endsWith('/candidates') ? { ...pool, items:rows } : report)))
  const view = mount(FlowPick, { props:{ status } })
  await flushPromises()
  const tabs = view.findAll('[aria-label="筛选结果"] button')
  expect(tabs[0].attributes('aria-pressed')).toBe('true')
  expect(tabs[0].text()).toContain('强势蓄势')
  expect(tabs.map(button=>button.get('span').text())).toEqual(['11','12','5','0','7'])
  const summary = view.get('.outcome')
  expect(summary.text()).toContain('强势蓄势 11 只')
  expect(summary.text()).toContain('其中正式入选 4 只')
  expect(summary.get('.stock strong').text()).toBe('候选2')
  expect(summary.text()).toContain('原量价第 2 名')
  expect(summary.text()).toContain('模拟计划仍按原量价首名执行')
  expect(summary.findAll('a').map(link=>link.attributes('href'))).toEqual([
    '#quotes?code=600002&day=2026-12-16','#quotes?code=600001&day=2026-12-16'
  ])
  expect(view.findAll('.symbol')).toHaveLength(10)
  expect(view.get('[data-field="排名"]').text()).toBe('2')
  expect(view.get('.strength-line').text()).toContain('强势 3 天')
  expect(view.get('.strength-line').text()).toContain('放量 2 次')
  expect(view.get('.strength-line').text()).toContain('行业 2 / 9')
  await view.get('[aria-label="下一页"]').trigger('click')
  expect(view.get('.symbol').text()).toContain('600012')
  const pattern = view.get('select[aria-label="筛选形态"]')
  await pattern.setValue('nr7')
  expect(view.get('.symbol').text()).toContain('600009')
  expect(view.get('.pool').text()).toContain('未满足趋势')
  await view.get('.chart-link').trigger('click')
  const panel = view.get('dialog')
  expect(panel.text()).toContain('1.35 亿元')
  expect(panel.text()).toContain('5.67%')
  expect(panel.text()).toContain('+11.30%')
  expect(panel.text()).toContain('行业前 30%')
  expect(panel.text()).toContain('不能证明具体游资参与')
  expect(panel.text()).toContain('未满足趋势')
  await panel.trigger('cancel')
  await pattern.setValue('all')
  await view.get('[aria-label="搜索量价候选"]').setValue('测试甲')
  expect(view.find('.symbol').exists()).toBe(false)
  await tabs[1].trigger('click')
  await view.get('.chart-link').trigger('click')
  await view.findAll('dialog nav button').find(b=>b.text()==='强势蓄势')!.trigger('click')
  expect(view.get('dialog').text()).toContain('暂无排名')
  expect(view.get('dialog').text()).toContain('可比同行不足 6 只')
  view.unmount()
})

test('强势为零时保持空列表，观察股符合强势也不能代替正式首名，原计划始终保留', async () => {
  const empty = items.map(row=>({ ...row, strength:strength(false) }))
  empty[0].strength = { ...strength(false), amount5:0, distance:0, return20:0, active_days:0,
    burst_days:0, failed:['缺少连续可比的20日行情'] }
  const watch = empty.map((row,i)=>({ ...row, state:'watch', strength:strength(i===0) }))
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(report))
    .mockResolvedValueOnce(Response.json({ ...pool, items:empty }))
    .mockResolvedValueOnce(Response.json({ ...report, breadth:.4, pick:null, reason:'主板上涨未过半', eligible:0 }))
    .mockResolvedValueOnce(Response.json({ ...pool, items:watch }))
    .mockResolvedValueOnce(Response.json(report))
    .mockResolvedValueOnce(Response.json({ ...pool, items:[{ ...items[0], strength:strength(true) }, ...items.slice(1)] }))
  vi.stubGlobal('fetch', fetch)
  const view = mount(FlowPick, { props:{ status } })
  await flushPromises()
  expect(view.get('.pool').text()).toContain('本次没有符合强势蓄势条件的股票')
  expect(view.find('.symbol').exists()).toBe(false)
  expect(view.get('.outcome').text()).toContain('暂无正式入选的强势股')
  expect(view.get('.outcome').text()).toContain('原量价首名 测试甲')
  await view.findAll('[aria-label="筛选结果"] button')[1].trigger('click')
  expect(view.get('.strength-line').text()).toContain('缺少连续可比')
  await view.get('.chart-link').trigger('click')
  await view.findAll('dialog nav button').find(b=>b.text()==='强势蓄势')!.trigger('click')
  expect(view.get('dialog').text()).toContain('缺少连续可比的20日行情')
  expect(view.find('dialog .measurements').exists()).toBe(false)
  await view.get('dialog').trigger('cancel')
  await view.get('[aria-label="刷新逆势补位"]').trigger('click')
  await flushPromises()
  expect(view.get('.outcome').text()).toContain('强势蓄势 1 只')
  expect(view.get('.outcome').text()).toContain('1 只强势股仅观察')
  expect(view.get('.watch-example').text()).toContain('测试甲 · 600001')
  expect(view.get('.watch-example a').attributes('href')).toBe('#quotes?code=600001&day=2026-12-16')
  expect(view.get('.outcome').text()).toContain('暂无正式入选的强势股')
  expect(view.get('.flow-pick').text()).toContain('不会触发买入')
  expect(view.get('[data-field="结果"]').text()).toBe('仅观察')
  await view.get('[aria-label="刷新逆势补位"]').trigger('click')
  await flushPromises()
  expect(view.get('.outcome').text()).toContain('与原量价首名一致')
  expect(view.findAll('.symbol')).toHaveLength(1)
  expect(fetch).toHaveBeenCalledTimes(6)
  view.unmount()
})

test('活跃营业部记录仅过滤强势列表，每次切组恢复原名单，空搜索不能放宽条件', async () => {
  const rows = items.map((row,i)=>({
    ...row, strength:{ ...strength(i!==1), public_buy_days:[1,3,11].includes(i) ? 1 : 0 }
  }))
  vi.stubGlobal('fetch', vi.fn(async (url:string) => Response.json(url.endsWith('/candidates') ? { ...pool, items:rows } : report)))
  const view = mount(FlowPick, { props:{ status } })
  await flushPromises()
  const desks = view.get('.desk-filter')
  expect(desks.text()).toContain('2 只')
  await view.get('[aria-label="下一页"]').trigger('click')
  await desks.trigger('click')
  expect(view.findAll('.symbol small').map(node=>node.text())).toEqual(['600004','600012'])
  expect(view.get('[data-field="排名"]').text()).toBe('4')
  expect(view.get('.stock strong').text()).toBe('测试甲')
  expect(view.get('.strength-line').text()).toContain('买入上榜 1 天')
  const query = view.get('[aria-label="搜索量价候选"]')
  await query.setValue('测试甲')
  expect(view.find('.symbol').exists()).toBe(false)
  await desks.trigger('click')
  expect(view.get('.symbol').text()).toContain('测试甲')
  expect(desks.attributes('disabled')).toBeDefined()
  await query.setValue('')
  await desks.trigger('click')
  const tabs = view.findAll('[aria-label="筛选结果"] button')
  await tabs[1].trigger('click')
  expect(view.find('.desk-filter').exists()).toBe(false)
  await tabs[0].trigger('click')
  expect(view.get('.desk-filter').attributes('aria-pressed')).toBe('false')
  expect(view.findAll('.symbol')).toHaveLength(10)
  view.unmount()
})

test('营业部上榜资料不全时隐藏列表筛选，仍在个股分析核对，区分未上榜、资料缺失和旧接口，保留原排名', async () => {
  const values = [0, null, 5, undefined]
  const rows = items.map((row,i)=>({
    ...row, strength:{ ...strength(i<4), public_buy_days:values[i] }
  }))
  vi.stubGlobal('fetch', vi.fn(async (url:string) => Response.json(url.endsWith('/candidates') ? { ...pool, items:rows } : report)))
  const view = mount(FlowPick, { props:{ status } })
  await flushPromises()
  const title = '20 日活跃营业部买入上榜'
  expect(view.text()).not.toContain(title)
  expect(view.find('.desk-filter').exists()).toBe(false)
  expect(view.get('.stock strong').text()).toBe('测试甲')
  expect(view.findAll('.symbol small').map(node=>node.text())).toEqual(items.slice(0,4).map(row=>row.code))
  const analyze = view.findAll('.chart-link')
  for (const [i,label] of ['未见记录','资料不全','5 天',''].entries()) {
    await analyze[i].trigger('click')
    const dialog = view.get('dialog')
    if (label) {
      expect(dialog.text()).toContain(title+label)
      expect(dialog.text()).toContain('当前复核，不参与当时选股，也不影响排序')
      expect(dialog.text()).toContain('未见记录不代表营业部不看好')
    } else {
      expect(dialog.text()).not.toContain(title)
    }
    await dialog.trigger('cancel')
  }
  view.unmount()
})
