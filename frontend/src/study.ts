/** 复盘只读模型，独立于模拟账户的委托接口。 */
export interface Sample {
  code:string
  name:string
  sector:string
  time:string
  change:number
  price:number
  active:boolean
}

export interface Breadth {
  codes?:string[]
  name:string
  count:number
  up:number
  share:number
  mean:number
  active:number
  strong:boolean
  leading?:boolean
  news?:number
  sectors?:string[]
  source?:{link:string,title:string,published:string,first_seen:string}
}
export interface Setup {
  code:string
  name:string
  state:string
  time:string
  support:number
  pressure:number
  ratio:number
  price:number
  change:number
}
export interface TrialOrder {
  name:string
  code:string
  signal:number
  state:string
  limit:number
  quote_time?:string
  entry_time?:string
  entry?:number
  mark:number
  mark_day?:string
  exit?:number
  exit_day?:string
  reason:string
  pnl?:number
  delays?:{day:string,reason:string}[]
}
export interface Trial {
  replay:boolean
  start:string
  capital:number
  groups:{name:string,cash:number,equity:number,change:number,fees:number,filled:number,orders:TrialOrder[]}[]
}
export interface StudyBrief {
  model:string
  requested:string
  focus:{index:number,check:string,action:string}[]
}
export interface Study {
  id:number
  day:string
  prior:string
  observed:string
  valid:number
  market:{covered:number,samples?:Record<string,Sample>,sectors:Breadth[],topics:Breadth[]}
  shapes:Setup[]
  failures:{reason:string,count:number}[]
  facts:{text:string,title?:string,link?:string}[]
  brief:StudyBrief|null
  trial:Trial|null
}
export interface StudyResponse {
  days:string[]
  rounds:{id:number,observed:string}[]
  report:Study|null
}
