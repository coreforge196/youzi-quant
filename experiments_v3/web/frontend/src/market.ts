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

export interface Selection extends Batch {
  picks: PickRow[]
  missing?: string[][]
}

export type JobKind = 'collect' | 'select'
export interface Status {
  latest: (Batch & { published: boolean }) | null
  jobs: {
    id: number
    kind: JobKind | 'daily'
    state: 'running' | 'failed' | 'success'
    started: string
    message: string
  }[]
}

/** 旧快照只有日期、收盘，完整日线另含开、高、低、成交量和金额。 */
export type Bar = [string, number, number?, number?, number?, number?, number?]

export async function api<T>(path: string, post = false): Promise<T> {
  const response = await fetch('/api/v1/' + path, post ? {
    method: 'POST', headers: { 'X-Lab': 'local' }
  } : {})
  if (!response.ok) throw new Error((await response.json()).detail || '请求失败')
  return response.json()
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
