<script setup lang="ts">
/** 盘中最高价、到期可兑现净收益与账户表现分开统计。 */
import { ref } from 'vue'
import DataList from '@/DataList.vue'
import { percent } from '@/market'

interface Level {
  level:number
  signals:number
  pending:number
  missing:number
  blocked:number
  closed:number
  delayed:number
  touched:number
  doubled:number
  lost20:number
  win:number|null
  mean:number|null
  worst:number|null
  account:{closed:number,remaining:number,total:number,annual:number|null,win:number|null,drawdown:number,balance:number}
}
interface Rebound {
  strategy:string
  stress:boolean
  start:string
  end:string
  closed:number
  total:number
  win:number|null
  drawdown:number
  annual:number
}
export interface Boards {
  rebound?:{total:number,end:string,results:Rebound[]}
  start:string
  end:string
  horizon:number
  account_start:string
  groups:Level[]
}
defineProps<{report:Boards}>()
const panel = ref<'events' | 'account' | 'rebound'>('events')
const label=(r:Level)=>['','首板','二连板','三连板'][r.level]
const ratio=(count:number,total:number)=>total?100*count/total:null
const rate=(n:number|null)=>n==null?'—':n.toFixed(2)+'%'
</script>

<template>
  <section class="boards" aria-label="连板月度检验">
    <div class="periods" role="group" aria-label="连板检验范围">
      <button :aria-pressed="panel==='events'" @click="panel='events'">单笔事件</button>
      <button :aria-pressed="panel==='account'" @click="panel='account'">组合回测</button>
      <button v-if="report.rebound" :aria-pressed="panel==='rebound'" @click="panel='rebound'">首板回踩</button>
    </div>
    <template v-if="panel==='events'">
      <h3>连板后，{{ report.horizon }} 个交易日内有多少能翻倍？</h3>
      <p>{{ report.start }} 至 {{ report.end }}，沪深非 ST 主板，信号价和次日开盘价均为 1～15 元。开盘触及涨跌停、停牌等不买。以下比例只计已退出事件。</p>
      <DataList label="连板单笔事件" :items="report.groups" :identify="r=>String(r.level)" :reset="report.end"
        :fields="{形态:label,已退出:r=>r.closed,盘中触及翻倍:r=>ratio(r.touched,r.closed),到期净翻倍:r=>ratio(r.doubled,r.closed),净亏至少两成:r=>ratio(r.lost20,r.closed),胜率:r=>r.win,平均收益:r=>r.mean,最差单笔:r=>r.worst}">
        <template #盘中触及翻倍="{row}">{{ row.touched }} 笔（{{ rate(ratio(row.touched,row.closed)) }}）</template>
        <template #到期净翻倍="{row}"><b>{{ row.doubled }} 笔（{{ rate(ratio(row.doubled,row.closed)) }}）</b></template>
        <template #净亏至少两成="{row}">{{ row.lost20 }} 笔（{{ rate(ratio(row.lost20,row.closed)) }}）</template>
        <template #胜率="{row}">{{ rate(row.win) }}</template>
        <template #平均收益="{row}">{{ percent(row.mean) }}</template>
        <template #最差单笔="{row}">{{ percent(row.worst) }}</template>
      </DataList>
      <p>触及按最高价计算。净翻倍要求第 20 日收盘能卖、扣费后仍赚至少 100%。到期封跌停或停牌则顺延，计入最终盈亏，不计月内净翻倍。个股事件可能重叠。</p>
      <details>
        <summary>查看买入受阻、缺数和顺延笔数</summary>
        <DataList label="连板信号核对" :items="report.groups" :identify="r=>String(r.level)" :reset="report.end"
          :fields="{形态:label,总信号:r=>r.signals,买入受阻:r=>r.blocked,缺数:r=>r.missing,待完成:r=>r.pending,已退出:r=>r.closed,其中顺延:r=>r.delayed}"/>
      </details>
    </template>
    <template v-else-if="panel==='account'">
      <h3>4 万元组合回测</h3>
      <p>{{ report.account_start }} 至 {{ report.end }}，各组独立回放。按信号日成交额从高到低选股，每股预算六分之一，最多三股。日线估算成交，无法核实盘口排队。仅做回测。</p>
      <DataList label="连板账户回放" :items="report.groups" :identify="r=>String(r.level)" :reset="report.end"
        :fields="{形态:label,平仓:r=>r.account.closed,持仓:r=>r.account.remaining,胜率:r=>r.account.win,净收益:r=>r.account.total,年化:r=>r.account.annual,最大回撤:r=>r.account.drawdown,期末净值:r=>r.account.balance}">
        <template #胜率="{row}">{{ rate(row.account.win) }}</template>
        <template #净收益="{row}">{{ percent(row.account.total) }}</template>
        <template #年化="{row}">{{ percent(row.account.annual) }}</template>
        <template #最大回撤="{row}">{{ percent(row.account.drawdown) }}</template>
        <template #期末净值="{row}">{{ row.account.balance.toFixed(2) }} 元</template>
      </DataList>
    </template>
    <template v-else-if="report.rebound">
      <h3>首板后等回踩，能改善五日收益吗？</h3>
      <p>截至 {{ report.rebound.end }}，共 {{ report.rebound.total }} 次回踩再转强。首板后先跌一天，再收涨一天，收盘在首板价的 95%～103%。季度模型仅用此前已退出样本。</p>
      <p>本组统一为 2～10 元，次日限价买入，买入后第 5 个交易日计划退出。两个时期各从 4 万元开始。压力费用在买入和卖出时各增加 0.1 个百分点。</p>
      <DataList label="首板回踩检验" :items="[...report.rebound.results].sort((a,b)=>b.start.localeCompare(a.start))"
        :identify="r=>r.strategy+r.start+r.stress" :reset="report.rebound.end"
        :fields="{方案:r=>r.strategy,开始:r=>r.start,截至:r=>r.end,费用:r=>r.stress?'压力':'标准',平仓:r=>r.closed,胜率:r=>r.win,净收益:r=>r.total,年化:r=>r.annual,最大回撤:r=>r.drawdown}">
        <template #胜率="{row}">{{ rate(row.win) }}</template>
        <template #净收益="{row}">{{ percent(row.total) }}</template>
        <template #年化="{row}">{{ percent(row.annual) }}</template>
        <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
      </DataList>
    </template>
  </section>
</template>

<style scoped>
.boards { border-top:1px solid var(--border) }
.periods { width:fit-content; flex-wrap:wrap; margin:14px 18px }
h3 { font-size:17px; margin:20px 18px 10px }
p { color:var(--muted); font-size:13px; line-height:1.75; margin:12px 18px }
summary { cursor:pointer; padding:6px 18px; color:var(--accent) }
</style>
