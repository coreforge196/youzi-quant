/** 收盘归档和盘中研究分开，策略由书签明确指定。 */
export const intradayStrategies={
  momentum:'盘中转强',
  rebound:'昨日回调转强',
  breakout:'缩量突破'
}
export const closeStrategies={strength:'强中择优（研究观察）',active:'活跃强股',close:'强势回调',burst:'急涨与连板',quiet:'缩量回调',volume:'放量上涨',custom:'自定义条件'}
export type IntradayStrategy=keyof typeof intradayStrategies
export type Strategy = 'flow' | 'stages' | IntradayStrategy | keyof typeof closeStrategies

/** 日常入口只显示量价择强，其他方法仅在用户明确打开工具或旧书签时生效。 */
export function selectedStrategy(hash: string): Strategy {
  const key = new URLSearchParams(hash.split('?')[1]).get('strategy')
  if (key === 'stages' || key === 'flow') return key
  if (key && (Object.hasOwn(intradayStrategies, key) || Object.hasOwn(closeStrategies, key))) {
    return key as Strategy
  }
  if (hash.split('?')[0] === '#filters') return 'custom'
  return hash.split('?')[0] === '#tools' ? 'stages' : 'flow'
}
