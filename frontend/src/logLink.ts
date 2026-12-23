/** 将筛选写入日志页地址，刷新及浏览器返回都保留原始范围。 */
import { jobNames } from '@/market'

type Kind = keyof typeof jobNames

export function logLink(kind:Kind, account?:number) {
  return '#logs?kind='+kind+((kind==='auto_buy' || kind==='auto_intraday') && account ? '&account='+account : '')
}

export function logTarget(hash:string) {
  const query = new URLSearchParams(hash.split('?')[1])
  const key = query.get('kind')
  if (!key || !Object.hasOwn(jobNames,key)) return undefined
  const kind = key as Kind
  const id = Number(query.get('account'))
  const account = (kind==='auto_buy' || kind==='auto_intraday') && Number.isSafeInteger(id) && id>0 ? id : undefined
  return {kind, account, label:jobNames[kind]+(account?' · 账户 '+account:'')}
}
