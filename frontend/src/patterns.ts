/** 盘后形态观察。只使用末日及此前的收盘价，所有价位均来自实际行情。 */
export type Signal = '买点观察' | '卖点预警' | '继续观察'
export interface Pattern {
  name: string
  signal: Signal
  support: number
  pressure: number
  trigger: number
  invalid: number
  reason: string
  scenario: string
  trend: [number, number]
  start: number
  end: number
}

/** 逐日截断。切换日才标记，窗口之前的已知数据仅用于计算当时信号。 */
export function transitions(prices:readonly number[]) {
  const points:{index:number,signal:Signal,name:string}[]=[]
  let previous:Signal='继续观察'
  for(let i=19;i<prices.length;i++){
    const result=pattern(prices.slice(i-19,i+1))
    if(result && result.signal!=='继续观察' && result.signal!==previous){
      points.push({index:i,signal:result.signal,name:result.name})
    }
    previous=result?.signal ?? '继续观察'
  }
  return points
}

/** 20 根收盘价的线性拟合仅画在已有日期之内。 */
function fit(values: number[]): [number, number] {
  const avg = values.reduce((a,b) => a+b, 0) / 20
  const slope = values.reduce((sum,x,i) => sum + (i-9.5)*x, 0) / 665
  return [avg - slope*9.5, avg + slope*9.5]
}

export function pattern(closes: readonly number[], live=false): Pattern | undefined {
  const p = closes.slice(-20)
  if (p.length !== 20 || p.some(v => !Number.isFinite(v) || v <= 0)) return
  const close = p[19]
  const ma5 = p.slice(15).reduce((a,b) => a+b, 0)/5
  const trend = fit(p)
  let start = 4
  let end = 18
  let support = Math.min(...p.slice(4,19))
  let pressure = Math.max(...p.slice(4,19))
  let signal: Signal = '继续观察'
  let name = pressure <= support*1.12 ? '箱体整理' : '区间震荡'
  let reason = '尚未出现突破、回踩或转弱信号'
  let trigger = pressure
  let invalid = support
  const retest = [18,17,16].find(i => {
    const high = Math.max(...p.slice(i-15,i))
    return p[i] > high && close < p[i] && close <= high*1.02 && Math.min(...p.slice(i+1)) >= high
  })

  if (close < support) {
    name = '跌破支撑'
    signal = '卖点预警'
    reason = (live?'当前报价':'收盘')+'跌破此前 15 根收盘低点'
    trigger = support
    invalid = Math.max(support, p[18])
  } else if (close < ma5 && close < p[14]) {
    name = '短线转弱'
    signal = '卖点预警'
    reason = (live?'当前报价':'收盘')+'低于 MA5，且 MA5 较前一日下降'
    trigger = Number(ma5.toFixed(2))
    invalid = Math.max(trigger, p[18])
  } else if (retest !== undefined) {
    name = '突破回踩'
    signal = '买点观察'
    start = retest - 15
    end = retest - 1
    support = Math.min(...p.slice(start, end+1))
    pressure = Math.max(...p.slice(start, end+1))
    reason = '近 3 根曾突破前高，回落至突破位上方 2% 内且'+(live?'当前报价':'收盘')+'未失守'
    trigger = p[18]
    invalid = pressure
  } else if (close > pressure && pressure <= support*1.12) {
    name = '箱体突破'
    signal = '买点观察'
    reason = '此前 15 根收盘区间振幅不超过 12%，'+(live?'当前报价':'本次收盘')+'突破上沿'
    trigger = close
    invalid = pressure
  } else if (close > pressure) {
    name = '宽幅区间创新高'
    reason = '已超过此前 15 根收盘高点，前期区间振幅超过 12%，不满足窄幅箱体条件'
    trigger = close
    invalid = pressure
  } else if (trend[1] > trend[0] && close < p[18] && close >= ma5 && close > p[14]) {
    name = '上升趋势回调'
    signal = '买点观察'
    reason = '20 根拟合线向上，'+(live?'当前报价':'收盘')+'回落但仍站在上行的 MA5 上方'
    trigger = p[18]
    invalid = Number(ma5.toFixed(2))
  }
  const scenario = signal === '卖点预警'
    ? `次日收盘仍低于 ${trigger.toFixed(2)} 元则延续预警，收复 ${invalid.toFixed(2)} 元则解除`
    : signal === '买点观察'
      ? `次日收盘突破 ${trigger.toFixed(2)} 元再确认，跌破 ${invalid.toFixed(2)} 元则失效`
      : close > pressure
      ? `后续观察收盘能否守住前高 ${pressure.toFixed(2)} 元`
      : `次日观察收盘能否突破 ${pressure.toFixed(2)} 元，跌破 ${support.toFixed(2)} 元需警惕`
  return { name, signal, support, pressure, trigger, invalid, reason, scenario, trend, start, end }
}
