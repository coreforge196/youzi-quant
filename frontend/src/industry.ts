/** 以信号时刻为上界。行业筛选只作用于当前页面，不改归档或模拟委托。 */
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { api } from '@/market'

interface Group {count:number, up:number, mean:number, strong:boolean}
export interface IndustrySnapshot {vintage:string|null, groups:Record<string,Group>}
interface Topic {
  count:number
  risks:number
  article:{title:string,link:string,published:string,first_seen:string,source:string,status:string,tone:string}
}
interface Context {
  at:string
  vintage:string|null
  mapping:Record<string,string>
  close_day:string|null
  sectors:Record<string,{label:string,topics:string[],close:Group|null}>
  topics:Record<string,Topic>
}
interface Candidate {code:string}

/** 行业快照和盘中统计必须来自同一分类版本。 */
export function useIndustry(at:()=>string|null|undefined, pool:()=>Candidate[], live?:()=>IndustrySnapshot|undefined) {
  const data=shallowRef<Context>()
  const error=ref('')
  const sector=ref('')
  const topic=ref('')
  const strong=ref(false)
  const recommended=ref(true)
  function reset(){
    sector.value=''
    topic.value=''
    strong.value=false
  }
  watch(at,async(value,_,cleanup)=>{
    let stale=false
    cleanup(()=>{stale=true})
    if(value?.slice(0,10)!==data.value?.at?.slice(0,10)) reset()
    data.value=undefined
    error.value=''
    if(!value) return
    try {
      const next=await api<Context>('events/context?at='+encodeURIComponent(value))
      if (!stale && next.mapping) data.value=next
    } catch {
      if(!stale) error.value='行业数据读取失败，已保留原名单'
    }
  },{immediate:true})
  const snapshot=computed(()=>{
    const capture=live?.()
    return capture?.vintage && capture.vintage===data.value?.vintage ? capture : undefined
  })
  const groups=computed(()=>{
    const context=data.value
    if(!context) return {}
    return Object.fromEntries(Object.entries(context.sectors).map(([key,s])=>{
      const stats=snapshot.value ? snapshot.value.groups[key] : s.close
      const topics=s.topics.map(name=>({name,...context.topics[name]}))
      return [key,{key,label:s.label,topics,stats}]
    }))
  })
  function find(code:string){
    const key=data.value?.mapping[code]
    return key ? groups.value[key] : undefined
  }
  function matches(code:string){
    const item=find(code)
    return (!sector.value || sector.value===item?.key) &&
      (!topic.value || item?.topics.some(t=>t.name===topic.value)) &&
      (!strong.value || item?.stats?.strong)
  }
  const names=computed(()=>new Set(pool().map(p=>data.value?.mapping[p.code]).filter(Boolean)))
  const options=computed(()=>Object.values(groups.value).filter(s=>names.value.has(s.key)))
  const choices=computed(()=>[...new Set(options.value.flatMap(s=>s.topics.map(t=>t.name)))])
  const active=computed(()=>!!(sector.value || topic.value || strong.value))
  const statsAt=computed(()=>snapshot.value ? '本轮范围内报价' : data.value?.close_day ? data.value.close_day+' 主板收盘' : '未取得涨跌样本')
  /** 优先行业强势，其次为没有风险提示的明确积极报道，同档保留策略顺序。 */
  function priority(code:string) {
    const item=find(code)
    if(!item) return 0
    const evidence=item.topics.some(t=>t.article.tone==='积极措辞' &&
      ['交易所发布','媒体报道'].includes(t.article.status)) && !item.topics.some(t=>t.risks)
    return (item.stats?.strong?2:0)+(evidence?1:0)
  }
  function rankCandidates<T extends Candidate>(rows:T[], eligible:(r:T)=>boolean=()=>true) {
    if(!recommended.value) return rows
    return rows.filter(eligible).sort((a,b)=>priority(b.code)-priority(a.code))
  }
  return reactive({data,error,sector,topic,strong,active,statsAt,reset,options,choices,find,matches,recommended,rankCandidates,priority,
    count:computed(()=>pool().filter(r=>matches(r.code)).length),
    covered:computed(()=>pool().filter(r=>find(r.code)).length),
    total:computed(()=>pool().length)})
}

export type IndustryFilterState=ReturnType<typeof useIndustry>
