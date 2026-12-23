export interface PickRow {
  code: string
  name: string
  sector: string
  rank: number
  price: number
  r: number
  prev: number
  r5: number
  avg: number
  amount: number
  count: number
  dates: string
  moves?: (number | null)[]
}

interface Batch {
  id: string
  date: string
  stamp: string
  total: number
  valid: number
  issues: Record<string, number>
}

export interface PricePlan {
  min_fen: number
  max_fen: number
  capital: number
}

export interface Selection extends Batch {
  price_band?: [number, number]
  picks: PickRow[]
  missing?: string[][]
}

export interface Schedule {
  enabled: boolean
  sync_market?: boolean
  run_time: string
  retry_minutes: 15 | 30 | 60 | 120
}

export const stageTimes = {auction:'09:25', tail:'14:50', preview:'15:05', recheck:'15:30'} as const
export type StageKind = keyof typeof stageTimes
export const jobNames = {
  model_paper:'模型对照', train:'短线模型训练', news:'题材采集', auction:'竞价观察', tail:'尾盘选股', preview:'收盘初选', recheck:'收盘复核',
  discovery: '盘中发现', auto_buy: '收盘模拟买入', auto_intraday: '盘中模拟买入', daily: '晚间归档', collect: '更新行情', select: '策略选股',
  increment: '沪深日线更新', history: '历史日线库', verify: '离线验证', baseline: '基线复核'
} as const
export type JobKind = Exclude<keyof typeof jobNames, StageKind | 'news' | 'daily' | 'auto_buy' | 'auto_intraday' | 'model_paper'>
export interface Status {
  stages?: Record<StageKind,boolean>
  model_paper?: {enabled:boolean, started:string|null}
  training?: {enabled:boolean,processed:string|null,retry_after:string|null}
  news_enabled?: boolean
  discovery_enabled?: boolean
  market_cutoff?: string
  market_cutoff_hour?: number
  plan?: PricePlan | null
  schedule?: Schedule
  last_check?: string | null
  latest: (Batch & { published: boolean }) | null
  has_more_jobs?: boolean
  jobs: {
    id: number
    kind: JobKind | StageKind | 'news' | 'daily' | 'auto_buy' | 'auto_intraday' | 'model_paper'
    account?: number | null
    origin?: 'manual' | 'scheduled' | 'linked' | 'config' | null
    finished?: string | null
    state: 'running' | 'failed' | 'success'
    started: string
    message: string
  }[]
}

/** 旧快照只有日期、收盘，完整日线另含开、高、低、成交量和金额。 */
export type Bar = [string, number, number?, number?, number?, number?, number?]

export async function api<T>(path: string, action: boolean | Schedule | PricePlan | { post: object } | { put: object } | { delete: object } = false): Promise<T> {
  const options = typeof action === 'object' ? action : undefined
  const method = options && 'delete' in options ? 'DELETE' :
    action === true || (options && 'post' in options) ? 'POST' : 'PUT'
  const body = options && 'delete' in options ? options.delete :
    options && 'post' in options ? options.post : options && 'put' in options ? options.put : options
  const response = await fetch('/api/v1/' + path, action ? {
    method,
    headers: { 'X-Lab': 'local', 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  } : {})
  if (!response.ok) {
    const detail = (await response.json()).detail
    throw new Error(typeof detail === 'string' ? detail : '参数无效，请检查设置')
  }
  return response.json()
}

/** 日 K 与量柱比较当日收开，平盘使用中性色；列表涨跌幅仍相对昨收。 */
export function candleTone(open: number, close: number): 'red' | 'down' | 'muted' {
  if (close === open) return 'muted'
  return close > open ? 'red' : 'down'
}

export function percent(value: number | null): string {
  if (value === null) return '—'
  return (value > 0 ? '+' : '') + value.toFixed(2) + '%'
}

export function tone(value: number | null): string {
  if (!value) return ''
  return value > 0 ? 'up' : 'down'
}

/** 前窗不足时不画均线，禁止使用居中窗口。 */
export function mean(bars: Bar[], count: number): (number | null)[] {
  return bars.map((_, i) => {
    if (i + 1 < count) return null
    const window = bars.slice(i + 1 - count, i + 1)
    return window.reduce((sum, bar) => sum + bar[1], 0) / count
  })
}
