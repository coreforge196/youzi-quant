/** 临时日 K 只叠加在当前图表上，切股、隐藏或失去有效报价时撤下。 */
import { onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { api, type Bar } from '@/market'

export interface LiveCandle {
  state:'snapshot'
  code:string
  prior:string
  previous:number
  time:string
  change:number
  source:string
  bar:Bar
}

type Response = LiveCandle | {state:'verified'|'unavailable'|'gap'|'closed'|'history'}

export function useLiveCandle(props:{code:string,live?:boolean,day?:string}, bars:Ref<Bar[]>, verified:()=>void) {
  const snapshot=ref<LiveCandle>()
  const message=ref('')
  let version=0
  let timer:number|undefined

  async function refresh() {
    const current=++version
    window.clearTimeout(timer)
    const prior=bars.value.at(-1)
    if (!props.live || document.hidden || !prior || prior.length<6 || (props.day && props.day!==prior[0])) {
      snapshot.value=undefined
      message.value=''
      return
    }
    try {
      const result=await api<Response>(`live-candle/${props.code}/${prior[0]}`)
      if (version!==current) return
      message.value=''
      if (result.state==='snapshot' && result.code===props.code && result.prior===prior[0]
          && result.previous===prior[1] && result.bar[0]>prior[0]) {
        snapshot.value=result
      } else {
        snapshot.value=undefined
        if (result.state==='verified') verified()
        if (result.state==='gap' || result.state==='unavailable' || result.state==='snapshot') {
          message.value='未取得可衔接的最新报价，仅显示已核验日线'
        }
      }
    } catch {
      if (version!==current) return
      snapshot.value=undefined
      message.value='报价暂不可用，仅显示已核验日线'
    }
    if (version===current) timer=window.setTimeout(refresh,30000)
  }
  watch([bars,()=>props.live,()=>props.code,()=>props.day],()=>{
    snapshot.value=undefined
    refresh()
  },{immediate:true})
  document.addEventListener('visibilitychange',refresh)
  onBeforeUnmount(()=>{
    version++
    window.clearTimeout(timer)
    document.removeEventListener('visibilitychange',refresh)
  })
  return {snapshot,message}
}
