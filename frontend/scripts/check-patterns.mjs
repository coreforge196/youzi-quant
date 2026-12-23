/** 只读本机增量日线，按预登记条件评估图标，禁止写入选股或模拟账户。 */
import { DatabaseSync } from 'node:sqlite'
import { fileURLToPath } from 'node:url'
import { transitions } from '../src/patterns.ts'

const db = new DatabaseSync(fileURLToPath(new URL('../../data/increment/daily.sqlite', import.meta.url)), {readOnly:true})
const days = db.prepare("SELECT day FROM sessions WHERE day<='2026-12-16' ORDER BY day").all().map(r=>r.day)
const stocks = new Map()
for (const row of db.prepare(`
  SELECT p.*, f.symbol IS NOT NULL AS adjusted
  FROM prices p JOIN sessions s USING(day) LEFT JOIN factors f USING(day,symbol)
  WHERE s.ready=1 AND day<='2026-12-16' AND substr(p.symbol,1,2) IN ('00','60')
  ORDER BY p.day
`).iterate()) {
  if (!stocks.has(row.symbol)) stocks.set(row.symbol, Array(days.length).fill(null))
  stocks.get(row.symbol)[days.indexOf(row.day)] = row
}
db.close()
const fen = v=>Math.round(v*100)
const valid = r=>r && r.trading===1 && r.volume>0 && r.close>0 && r.pc>0 && r.st===0 && !/ST|退/i.test(r.name.normalize('NFKC'))
const inBand = price=>price>=1 && price<=15
const trade = row=>valid(row) && fen(row.opening)>Math.round(fen(row.pc)*9/10)
    && fen(row.opening)<Math.round(fen(row.pc)*11/10)
const results = new Map()
function evaluate(bars,i,marks,group,fixed) {
  const key=group+(fixed?'·次日退出':'·预警或到期')
  if (!results.has(key)) results.set(key,{signals:0,tail:0,skipped:0,pending:0,returns:[]})
  const stats=results.get(key)
  stats.signals++
  if (i+4>=bars.length) {stats.tail++;return}
  const buy=bars[i+1]
  if (!trade(buy) || buy.adjusted || !inBand(buy.opening) || fen(buy.pc)!==fen(bars[i].close)
      || buy.opening>bars[i].close) {stats.skipped++;return}
  let exit = fixed ? i+2 : i+4
  for (let k=i+2;k<bars.length;k++) {
    const row = bars[k]
    if (!row || row.adjusted || fen(row.pc)!==fen(bars[k-1].close)) break
    if (marks.get(k-1)==='卖点预警') exit=Math.min(exit,k)
    if (k<exit || !trade(row)) continue
    const cost=fen(buy.opening)*100
    const gross=fen(row.opening)*100
    stats.returns.push(((gross-Math.round(gross*13/10000))/(cost+Math.round(cost*8/10000))-1)*100)
    return
  }
  stats.pending++
}
for (const [code,bars] of stocks) {
  const active=bars.flatMap((row,i)=>row?.trading && row.volume>0 ? [i] : [])
  const marks=new Map(transitions(active.map(i=>bars[i].close)).map(m=>[active[m.index],m.signal]))
  for (let i=20;i<bars.length;i++) {
    const row=bars[i]
    if (!valid(row) || !inBand(row.close) || !(Date.parse(row.day)-Date.parse(row.listed)>=90*86400000)) continue
    const series=bars.slice(i-20,i+1)
    if (!series.every(valid)) continue
    const groups=['全部']
    if (marks.get(i)==='买点观察') {
      groups.push('原标记')
      if (code==='600103') groups.push('600103')
      const last=fen(row.close)
      if (last*100<fen(row.pc)*103 && last*100<=fen(series[15].close)*105
          && last*100<=fen(series[0].close)*112 && last*100<=Math.min(...series.slice(1).map(b=>fen(b.close)))*115)
        groups.push('限制涨幅')
    }
    for (const group of groups) {
      evaluate(bars,i,marks,group,false)
      evaluate(bars,i,marks,group,true)
    }
  }
}
console.log(days[0],days.at(-1),days.length)
for (const [key,{signals,tail,skipped,pending,returns}] of results) {
  const n=returns.length
  returns.sort((a,b)=>a-b)
  const median=(returns[Math.floor(n/2)]+returns[Math.floor((n-1)/2)])/2
  const rate=value=>n?value.toFixed(2)+'%':'—'
  if (signals!==tail+skipped+pending+n) throw Error('事件计数不一致')
  console.log([key,signals,tail,skipped,pending,n,rate(returns.reduce((a,b)=>a+b,0)/n),
    rate(median),rate(returns.filter(r=>r>0).length*100/n)].join(' | '))
}
