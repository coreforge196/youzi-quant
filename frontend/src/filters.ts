/** 同池试算参数与集合比较。正式选股记录只读。 */
import type { PickRow } from '@/market'

export interface Filters {
  minimum: number
  maximum: number
  previous: number
  turnover: number
  volume: 'any' | 'below' | 'at_least'
  multiple: number
  limit_up: boolean
}

const original: Filters = {
  minimum: -5, maximum: -1, previous: 8, turnover: 1, volume: 'any', multiple: 1, limit_up: true
}

export const templates: Record<string, Filters> = {
  '强势回调': original,
  '缩量回调': { ...original, volume: 'below' },
  '放量上涨': {
    ...original, minimum: 3, maximum: 8, previous: 0, volume: 'at_least', multiple: 1.5, limit_up: false
  }
}

export interface ScanRow extends Partial<Omit<PickRow, 'rank'>> {
  code: string
  name: string
  reason: string
  rank: number | null
  base: boolean
  base_reason?: string
  ratio?: number | null
}

export interface Result {
  date: string
  batch: string | null
  filters: Filters
  rows: ScanRow[]
}

export function compare(rows: ScanRow[]) {
  const picked = rows.filter(row => row.rank !== null)
  return {
    本次入选: picked,
    共同入选: picked.filter(row => row.base),
    仅本次: picked.filter(row => !row.base),
    仅原版: rows.filter(row => row.base && row.rank === null),
    全部股票: rows
  }
}

/** 按后端判定结果解释实际数值，避免用显示精度重新判定边界。 */
export function explainFailure(row: ScanRow, rule: Filters, baseline=false) {
  const reason = baseline ? row.base_reason : row.reason
  const limits = baseline ? original : rule
  switch (reason) {
    case '当日涨跌幅超出区间':
      return '当天涨跌幅为 '+row.r?.toFixed(2)+'%，' +
        (baseline ? '强势回调要求当天下跌 1%～5%' : '要求涨跌幅在 '+limits.minimum+'%～'+limits.maximum+'%')
    case '近 5 日均额不足':
      return '近 5 日平均成交额 '+row.avg?.toFixed(3)+' 亿元，要求至少 '+limits.turnover+' 亿元'
    case '此前 5 日涨幅不足':
      return '此前 5 日累计涨幅 '+row.prev?.toFixed(3)+'%，要求至少 '+limits.previous+'%'
    case '此前 5 日无核验涨停':
      return '此前 5 个交易日没有核验通过的涨停，要求至少 1 次'
    case '成交量未低于设定倍数':
    case '成交量未达到设定倍数':
      return reason+'。当天成交量为此前 5 日均量的 '+ratioText(row.ratio,limits.multiple)+' 倍，要求'+
        (limits.volume==='below'?'低于 ':'至少 ')+limits.multiple+' 倍'
    default:
      return reason || '该批次没有记录具体原因'
  }
}

export type Group = keyof ReturnType<typeof compare>

/** 避免量能倍数在阈值附近被舍入为相等，掩盖严格小于的判断。 */
export function ratioText(value: number | null | undefined, threshold: number): string {
  if (value == null) return '—'
  const shown = value.toFixed(3)
  if (Number(shown) === threshold && value !== threshold) {
    return (value < threshold ? '<' : '>') + threshold
  }
  return shown
}
