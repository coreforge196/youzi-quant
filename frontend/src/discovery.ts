/** 盘中观察与收盘入选名单分开，缺报价也保留第一次观测。 */
export interface Tick {
  name:string
  previous:number
  price:number
  open:number
  time:string
  peak:number
  change:number
  outside?:boolean
}
export interface Rating {
  total:number
  rank:number
  parts:{trend:number,position:number,liquidity:number,volume:number,retreat:number}
  ma5:number
  ma10:number
  deviation:number
  amount:number
  volume:number
  retreat:number
}
export interface Group {
  total:number
  valid:number
  up:number
  mean:number|null
}
export interface Comparison {
  reference:string
  top:Group
  rest:Group
  all:Group
}
export interface Observation {
  rating?:Rating | { unavailable:string }
  industry?:{name:string,day:string}
  anchor?:{rank:number,price:number}
  code:string
  first:string
  tracked:boolean
  initial:Tick
  current:Tick|null
  state:'active'|'ended'|'missing'
  follow:{time:string,price:number,change:number}|null
}
export interface Results {
  today:string
  band:number[]
  days:string[]
  rounds:{id:number,observed:string}[]
  scan:null|{
    id:number
    day:string
    prior:string
    total:number
    valid:number
    outside:number
    missing:number
    observed:string
    new:number
    elapsed:number
    rating_version?:string
    rated?:number
    comparison?:Comparison|null
    tracked_available:boolean
    rows:Record<string,Observation>
  }
}

export function rating(row:Observation) {
  return row.state==='active' && row.rating && 'rank' in row.rating ? row.rating : undefined
}

export function rankOrder(a:Observation,b:Observation) {
  const left=rating(a)?.rank ?? Number.MAX_SAFE_INTEGER
  const right=rating(b)?.rank ?? Number.MAX_SAFE_INTEGER
  return left-right || b.first.localeCompare(a.first) || a.code.localeCompare(b.code)
}

/** 价格用分取整，保留涨幅下限的等号，开盘价与日内最高涨幅用严格边界。 */
export function bounds(row:Observation, band:number[]) {
  const tick=row.current
  if(row.state!=='active' || !tick || !(tick.previous>0)) return
  const previous=Math.round(tick.previous*100)
  const open=Math.round(tick.open*100)
  const floor=Math.max(open+1, Math.ceil(previous*101/100), Math.round(band[0]*100))
  const peak=Math.ceil(previous*103/100)
  const ceiling=Math.round(band[1]*100)
  return {
    floor:(floor/100).toFixed(2),
    peak:(peak/100).toFixed(2),
    ceiling:ceiling<peak-1 ? (ceiling/100).toFixed(2) : null
  }
}

export function reason(row:Observation):string {
  const tick = row.current
  if (!tick) return '本轮没有有效报价，保留首次记录，暂停判断'
  if (tick.outside) return '现价已超出设定的价格范围'
  if (tick.peak >= 3) return '日内最高涨幅已达 3%，即使回落也不再符合'
  if (tick.price <= tick.open) return '现价已回到开盘价或以下'
  if (tick.change < 1) return '相对昨收的涨幅已低于 1%'
  return '现价高于开盘价，涨幅达到 1%，日内最高涨幅仍低于 3%'
}
