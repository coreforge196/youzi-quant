/** 信号摘要只含首名，完整初筛与排名由明细接口提供。多个页面挂载时共用进行中的请求，完成后不保留旧信号。 */
import { api } from '@/market'

interface FlowPick {
  code: string
  name?: string
  price: number
  score: number
  growth: number
  reason: string
}

/** 实验 82 的单仓模拟账户，所有比率均为百分数。 */
export interface FillReview {
  start:string
  end:string
  total:number
  win:number
  drawdown:number
  week_hits:number
  weeks:number
  month_hits:number
  months:number
}

export type OfficialStock = Pick<FlowCandidate,'code'|'name'|'price'|'change'|'score'|'rank'|'reason'> & {
  closes?:number[] | null
  industry?:string
  setup?:string | null
}

export interface OfficialList {
  day:string
  items:OfficialStock[]
  daily?:boolean
}

/** 与正式排名隔离的金叉观察，市值和金额单位为亿元，换手单位为百分点。 */
export interface GoldenStock {
  code:string
  name:string
  price:number
  change:number
  phase:string
  cap:number|null
  turn:number|null
  amount:number
  ratio:number
  near:boolean
  earlier?:boolean
  medium:boolean
  fresh:boolean
  volume:boolean
}

export interface FlowSignal {
  strategy_name?: string
  exit_policy?: 'official.shorten'
  golden?:GoldenStock[]
  golden_error?:string
  ranking?: OfficialStock[]
  daily?: OfficialStock[]
  daily_reason?: string
  strategy?: 'fill'
  branch?: 'strength' | 'sector'
  backtest?: FillReview | null
  model: 'flow'
  day: string | null
  quarter: string | null
  trained_through: string | null
  breadth: number | null
  industry_as_of?: string
  trend?: number
  candidates: number
  eligible: number
  pick: FlowPick | null
  reason: string
  ready: boolean
  accounts: number[]
}

export type PatternKey = 'nr7' | 'contraction' | 'pullback'

/** 形态按信号日计算，价差和均价为元，三段波幅及量能比为小数。 */
export interface PatternEvidence {
  matched: PatternKey[]
  width: number
  previous_min: number
  ranges: number[]
  dry: number
  ma10: number
  prior_ma10: number
  low: number
  prior_close: number
}

/** 强势日按近二十日统计，放量强势日按近十五日统计。金额为亿元，回撤和涨幅为小数。 */
export interface StrengthEvidence {
  matched: boolean
  active_days: number
  burst_days: number
  amount5: number
  distance: number
  return20: number
  industry_rank: number | null
  industry_size: number
  /** 只供核对。零天表示公开资料未见记录，空值表示资料不全，旧接口可省略。 */
  public_buy_days?: number | null
  failed: string[]
}

/** 百分比均为小数比例。市场不达标时个股合格者仅为观察。 */
export interface FlowCandidate {
  sector_stage?: 'outside' | 'paused' | 'scored' | null
  review_positive?: boolean | null
  weak_watch?: { location: number, up_amount_share: number, position: number | null } | null
  code: string
  name: string
  price: number
  change: number
  sector: number | null
  trend: boolean
  change5: number
  multiple: number
  ma20: number
  peak: number
  attribution?: {
    base: number
    factors: { name: string, value: number | null, unit: string, contribution: number }[]
  } | null
  patterns?: PatternEvidence
  strength?: StrengthEvidence | null
  setup?:string | null
  checks: boolean[] | null
  growth: number | null
  score: number | null
  rank: number | null
  state: 'eligible' | 'watch' | 'filtered'
  reason: string
}

/** 强中择优使用独立的相对排序分。弱市试算不生成正式首名。 */
export interface RankedStock {
  code: string
  name: string
  price: number
  change: number
  rank: number
  flow_rank: number
  score: number
  industry_rank: number
  industry_size: number
  burst_days: number
  attribution: NonNullable<FlowCandidate['attribution']>
}

export interface StrengthPreview {
  ready: boolean
  day: string | null
  reason: string
  quarter: string | null
  trained_through: string | null
  samples: number
  fields: number
  strong: number
  breadth: number | null
  items: RankedStock[]
}

export function loadStrength() {
  return api<StrengthPreview>('flow/strength')
}

export interface WaveMatch {
  code: string
  name: string
  price: number
  change: number
  rank: number
  models: string[]
  reason: string
}

/** 独立观察，不参与正式入选与模型排名。 */
export interface CoilWatch {
  code:string
  name:string
  price:number
  change:number
  amount:number
  ratio:number
  draw:number
  active:number
}

export interface WavePreview {
  coils?:CoilWatch[] | null
  ready: boolean
  reason: string
  trained_through?: string | null
  items: WaveMatch[]
}

/** 动态关注。收盘数据和查看时的新闻分开，不能用来回填历史信号。 */
export interface FocusStock {
  code:string
  name:string
  price:number
  change:number
  amount5:number
  liquid_days:number
  up_share:number
  active5:number
  active20:number
  bursts:number
  public_buy_days:number|null
  industry:string
  rank:number|null
  size:number
  breadth:number|null
  grade:string
  sustained:boolean
  reason:string
  article:{
    title:string, link:string, source:string, scope:string, cue:string, published:string, first_seen:string
  }|null
}
export interface FocusBoard {
  at:string
  vintage:string|null
  latest:string|null
  market:number
  reports:number|null
  items:FocusStock[]
}

export interface FlowPool {
  sector_floor?: number | null
  sector_paused?: boolean
  focus?:FocusBoard|null
  waves?: WavePreview | null
  omitted: number
  day: string | null
  ready: boolean
  reason: string
  items: FlowCandidate[]
}

export function loadCandidates() {
  return api<FlowPool>('flow/candidates')
}

/** 不采用表格当前顺序。排位断档、重复或与冻结首名不符时撤下整张名单。 */
export function officialStocks(signal:FlowSignal, rows:OfficialStock[]): OfficialStock[] {
  const ordered = [...rows].sort((a,b)=>(a.rank??0)-(b.rank??0))
  const first = ordered[0]
  if (!signal.ready || !signal.day || ordered.length!==signal.eligible ||
      ordered.some((row,i)=>row.rank!==i+1) || new Set(ordered.map(r=>r.code)).size!==ordered.length ||
      first?.code!==signal.pick?.code || first?.price!==signal.pick?.price || first?.score!==signal.pick?.score ||
      (signal.ranking && (signal.ranking.length!==ordered.length || ordered.some((r,i)=>signal.ranking?.[i].code!==r.code)))) {
    throw new Error('正式排名与收盘信号不一致，请刷新。')
  }
  return ordered
}

/** 每日候选只补充空榜。拒绝与交易信号混用、重复代码或错位排名。 */
export function dailyStocks(signal:FlowSignal, pool?:FlowCandidate[]):OfficialStock[] {
  const rows=signal.daily ?? []
  if (!rows.length) return []
  if (!signal.ready || !signal.day || signal.strategy!=='fill' || signal.pick || signal.eligible!==0 ||
      signal.ranking?.length || rows.length>Math.min(5,signal.candidates) ||
      new Set(rows.map(r=>r.code)).size!==rows.length ||
      rows.some((r,i)=>r.rank!==i+1 || !Number.isFinite(r.score) || !(r.price>=1 && r.price<=10) ||
        !Number.isFinite(r.change) || !/^\d{6}$/.test(r.code) ||
        (pool && !pool.some(p=>p.code===r.code && p.price===r.price && p.name===r.name)))) {
    throw new Error('每日推荐与核验数据不一致，请刷新。')
  }
  return rows
}

let pending: Promise<FlowSignal> | undefined

export function loadFlow(): Promise<FlowSignal> {
  if (!pending) pending = api<FlowSignal>('flow').finally(() => { pending = undefined })
  return pending
}
