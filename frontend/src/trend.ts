/** 仅描述图中截至最后一根日线的量价，不作为选股因子。 */
import { mean, percent, type Bar } from '@/market'

/** 基于图表已有的未复权价格统计，区间变化不等于复权收益。 */
export function describeTrend(bars: Bar[], period: number) {
  const shown = bars.slice(-period)
  const latest = shown.at(-1)
  if (!latest || shown.length < 2 || shown.some(row => !Number.isFinite(row[1]) || row[1] <= 0)) return
  const close = latest[1]
  const peak = shown.reduce((best, row) => row[1] >= best[1] ? row : best)
  const change = (close / shown[0][1] - 1) * 100
  const drop = (1 - close / peak[1]) * 100
  const average = mean(bars, 20).at(-1)
  const deviation = average ? (close / average - 1) * 100 : null
  const position = deviation === null ? '不足 20 根日线，暂不比较均线'
    : Math.abs(deviation) < 0.005 ? '收盘价与 20 日均线持平'
    : '收盘价' + (deviation > 0 ? '高于' : '低于') + ' 20 日均线 ' + Math.abs(deviation).toFixed(2) + '%'
  const volumes = bars.slice(-6).map(row => row[5])
  const valid = volumes.length === 6 && volumes.every(v => v !== undefined && Number.isFinite(v) && v > 0)
  const ratio = valid ? latest[5]! * 5 / volumes.slice(0, 5).reduce<number>((sum, v) => sum + v!, 0) : null
  const volume = ratio === null ? '成交量数据不足，暂不比较'
    : '当日成交量为此前 5 日均量的 ' + ratio.toFixed(2) + ' 倍'
  const pullback = drop < 0.005 ? '最新收盘为区间最高'
    : '较 ' + peak[0] + ' 的收盘高点 ' + peak[1].toFixed(2) + ' 元回落 ' + drop.toFixed(2) + '%'
  return {
    day: latest[0], count: shown.length, change, drop, deviation, ratio,
    summary: '首尾收盘价变化 ' + percent(change) + '，' + pullback + '。' + position + '，' + volume + '。'
  }
}
