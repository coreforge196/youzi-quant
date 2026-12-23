/** 买卖方向与扣费收益分别着色。未通过历史检查的样本只作观察。 */
import type { TimingEvent } from '@/useOutlook'

export function observing(event: TimingEvent) {
  return event.proof?.passed === false
}

export function eventLabel(event: TimingEvent) {
  const normal = {signal:'选', buy:'买', sell:'卖', gap:'断'}
  const watch = {signal:'观', buy:'入', sell:'出', gap:'断'}
  return (observing(event) ? watch : normal)[event.kind]
}

export function eventDetail(event: TimingEvent) {
  const normal = {signal:'收盘入选', buy:'模拟买入', sell:'模拟卖出', gap:'推演中止'}
  const watch = {signal:'收盘观察', buy:'观察入场', sell:'观察退出', gap:'推演中止'}
  return (observing(event) ? watch : normal)[event.kind]
}

export function netText(net: number) {
  return (net > 0 ? '+' : '') + net.toFixed(2) + '%'
}

export function summary(events: TimingEvent[], watch: boolean) {
  const nets = events.filter(e=>e.kind==='sell' && observing(e)===watch)
    .flatMap(e=>e.net==null ? [] : [e.net])
  if (!nets.length) return ''
  const wins = nets.filter(n=>n>0).length
  const losses = nets.filter(n=>n<0).length
  const average = nets.reduce((a,b)=>a+b,0)/nets.length
  return (watch ? '观察' : '模拟')+'平仓 '+nets.length+' 笔 · '+wins+' 盈 '+losses+' 亏 · 平均净收益 '+netText(average)
}
