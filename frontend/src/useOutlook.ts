/** 复用截至所选收盘日的估计，切换股票时丢弃上一请求。 */
import { ref, watch } from 'vue'
import { api } from '@/market'

interface Horizon {
  samples?:number
  control?:number
  spaced?:number
  days:number
  up:number
  median:number
  baseline:number
  low:number
  high:number
}
export interface Evidence {
  count:number
  average:number|null
  win:number|null
  passed:boolean
}
export interface TimingEvent {
  net?:number
  proof?:Evidence
  day: string
  kind: 'signal' | 'buy' | 'sell' | 'gap'
  price?: number
  reason: string
  model?: string
  signal?: string
  trigger?: string
}
export interface Timing {
  proof?:Evidence
  model: string
  status: string
  reason: string
  events: TimingEvent[]
}
export interface Technical {
  length?:number
  k?:number
  d?:number
  j?:number
  j_delta?:number
  dif?:number
  dea?:number
  macd?:number
  macd_delta?:number
  rsi6?:number
  rsi12?:number
  rsi24?:number
}
/** 最近 20 个交易日的收盘形态，与成交事件分别统计。 */
export interface Coil {
  day:string
  high:number
  draw:number
  ratio:number
  active:number
}
export interface Outlook {
  coils?:Coil[]
  timing?:Timing
  breakout?:Timing
  portfolio?:Timing
  macd_phase?:string | null
  technical?:Technical
  name?:string
  adjusted?:string[]
  previous?:number
  day:string
  first:string
  samples:number
  control:number
  excluded:number
  support:number
  close:number
  weak:boolean
  rising:boolean
  above:boolean
  /** 选定收盘日的 KDJ、MACD 和较前日变化，缺少连续行情时为空。 */
  indicators?:{
    k:number
    d:number
    j:number
    j_delta:number
    dif:number
    dea:number
    macd:number
    macd_delta:number
  } | null
  trend?:{ma5:number,ma20:number,pressure:number,r5:number,r20:number,extended:string[],volume:number}
  entry?:{
    trigger:number
    invalid:number
    gap:number
    pause:string
    rates:{days:number,hits:number,percent:number,baseline:number}[]
  }
  horizons:Horizon[]
  insufficient?:{days:number,samples:number,spaced:number}[]
  reviews?:{days:number,start:string,close:number,end:string,actual:number,median:number|null,error:number|null}[]
}

export function useOutlook(props:{code:string,day:string}) {
  const report = ref<Outlook>()
  const error = ref('')
  watch([()=>props.code,()=>props.day],async (_,__,cleanup) => {
    let stale = false
    cleanup(()=>{stale=true})
    report.value = undefined
    error.value = ''
    if (!props.day || !props.code) return
    try {
      const value = await api<Outlook>('outlook/'+props.code+'/'+props.day)
      if (!stale) report.value = value
    } catch (e) { if (!stale) error.value = String(e) }
  },{immediate:true})
  return {report,error}
}
