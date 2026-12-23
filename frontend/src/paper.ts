/** 金额与报价均以分传输，开户本金输入按元。 */
export const intradayTriggers = {
  prelaunch: '启动前转突破',
  breakout: '缩量突破确认',
  momentum: '盘中转强',
  flow: '逆势补位'
} as const
export const flowWindow = '09:30–09:40'
export const flowRules = '只选上一交易日核验后的逆势补位首名。次日 ' + flowWindow +
  ' 跟随定时盘中发现的新扫描，开盘价和盘中报价都须在 1～10 元及账户价带内，且低于昨收的 101%（向下取整到分）。' +
  '日内最高涨幅须低于 3%。' +
  '空仓时按可用资金和限价买入整手，预留手续费。提交后新增成交量足够才模拟成交，不追涨、不递补，新仓按智能止盈自动模拟退出，手动成交或关闭计划后余仓转为手动管理。'
export type IntradayTrigger = keyof typeof intradayTriggers
export interface Wallet {
  intraday_trigger?: IntradayTrigger
  single_full?: boolean
  auto_intraday?: boolean
  id: number
  day: string
  start: string
  capital: number
}
export interface Holding {
  exit_plan?: {
    version: 'official.shorten'
    age: number
    due: number
    note: string
    scores?: { gain: number, sign: number }
  }
  code: string
  name: string
  shares: number
  available: number
  cost: number
  close: number
  value: number
  pnl: number
  closes: number[]
  held?: number
  locked_today?: number
  since?: string
  suspended: boolean
}
export interface Ticket {
  source?: 'auto'|'intraday'|'auto_intraday'|'smart_exit'
  rank?: number
  id: number
  day: string
  code: string
  name: string
  side: 'buy' | 'sell'
  shares: number
  limit: number
  price?: number
  fee?: number
  pnl?: number
  state: 'pending' | 'filled' | 'expired' | 'cancelled'
  settled?: string
  reason: string
}
export interface Account extends Wallet {
  intraday_day?: string
  auto_buy: boolean
  auto_intraday?: boolean
  auto_message?: string
  version: number
  minimum: number
  maximum: number
  available: number
  cash: number
  market: number
  equity: number
  frozen: number
  realized: number
  fees: number
  following: string | null
  unverified_day: string | null
  holdings: Holding[]
  orders: Ticket[]
  ledger: { day:string, equity:number, market:number, cash:number }[]
}
export interface Quote {
  observed?:string
  code:string
  name:string
  close:number
  reason:string
  day:string
}

export function money(fen?: number) {
  return fen == null ? '—' : (fen / 100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})
}
