<script setup lang="ts">
/** 当前收盘判断与最近一次入选、买入和卖出分开展示。 */
import { computed } from 'vue'
import { ChartCandlestick } from 'lucide-vue-next'
import { eventDetail, eventLabel, netText, observing } from '@/timing'
import { tone } from '@/market'
import type { Timing } from '@/useOutlook'

const props = defineProps<{ timing:Timing, day:string, portfolio:boolean, breakout?:boolean }>()
const recent = computed(() => {
  const events = props.timing.events
  if (props.breakout) {
    const signal = events.map(e=>e.kind).lastIndexOf('signal')
    return signal < 0 ? events : events.slice(signal)
  }
  const start = events.map(e=>e.kind).lastIndexOf('buy')
  if (start < 0) return events.slice(-1)
  const signal = events[start].signal
  const from = signal && events[start-1]?.day===signal ? start-1 : start
  return events.slice(from).filter(e=>e.kind!=='signal' || e.day===signal || e.day===props.day)
})
const signal = computed(()=>props.breakout ? recent.value.find(e=>e.kind==='signal') : undefined)
const proof = computed(()=>props.breakout ? signal.value?.proof : props.timing.proof)
const last = computed(()=>recent.value.at(-1))
</script>

<template>
  <div aria-label="模型买卖点" class="timing" role="region">
    <h3><ChartCandlestick :size="18"/>{{ timing.model }}<small>{{ day }} 收盘</small></h3>
    <strong>{{ timing.status }}</strong>
    <p>{{ timing.reason }}</p>
    <p v-if="breakout" class="replay-note">按历史收盘逐日推演，仅作观察，不会向模拟账户下单。</p>
    <p v-if="timing.status==='等待买入' || timing.status==='突破确认，待次日开盘核验'">下一交易日开盘相对信号收盘涨跌不超过 3%，核验价带和交易状态后再模拟买入。</p>
    <div v-if="proof" class="proof">
      <b v-if="signal">{{ signal.day }} 确认前 · 同股同规则已结 {{ proof.count }} 笔</b>
      <template v-else><b>{{ proof.passed ? '历史条件通过' : '仅供观察' }}</b> · {{ timing.model }}已结 {{ proof.count }} 笔</template>
      <p v-if="proof.win!=null && proof.average!=null">胜率 {{ proof.win.toFixed(1) }}%　平均净收益 {{ netText(proof.average) }}</p>
      <p v-if="proof.count<8">已结样本不足 8 笔</p>
    </div>
    <h4 v-if="recent.length">
      {{ breakout ? '最近一次突破' : last && observing(last) ? '最近观察' : '最近信号' }}
      <span v-if="last?.net!=null" :class="tone(last.net)">单笔扣费后 {{ netText(last.net) }}</span>
    </h4>
    <div v-for="item in recent" :key="item.day+item.kind" class="point">
      <span v-if="breakout" class="replay-label">{{ {signal:'收盘确认',buy:'模拟买入',sell:'模拟卖出',gap:'未执行'}[item.kind] }}</span>
      <span v-else :aria-label="eventDetail(item)" :class="observing(item)?'watch':item.kind">{{ eventLabel(item) }}</span>
      <time>{{ item.day }}</time>
      <b v-if="item.price!=null">{{ item.price.toFixed(2) }} 元</b>
      <small>{{ !breakout && item.model ? item.model+' · ' : '' }}{{ item.reason }}<template v-if="item.trigger">（{{ item.trigger }} 触发）</template></small>
    </div>
    <small v-if="!breakout && last?.proof && !last.proof.passed" class="context-note">{{ last.model }}触发前 {{ last.proof.count }} 笔<template v-if="last.proof.average!=null && last.proof.win!=null">，胜率 {{ last.proof.win.toFixed(1) }}%，均值 {{ netText(last.proof.average) }}</template>，未达标。</small>
    <small v-if="!recent.length" class="context-note">这只股票在可查区间内没有模型买卖点。</small>
    <details v-if="!portfolio">
      <summary>买卖规则</summary>
      <p v-if="breakout">统计取信号前 750 个交易日内最近 20 笔平仓。前一日的五日涨幅不超过 5%、二十日涨幅不超过 12%。当日收盘超过此前五日收盘高点，成交量达到此前五日均量的 1.2 倍且 MACD 柱回升，次日开盘在个人价带内、未触及涨跌停且跳空不超过 3% 才模拟入场。止损 3%，盈利达 6% 后回撤 3%、跌破前五日收盘低点或持满五日，下一可卖开盘退出。</p>
      <p v-else>按每日趋势匹配回踩、突破或超跌修复。收盘触发后从次日开盘模拟，跳空超过 3% 取消买入。止损 3%，盈利达 6% 后回撤 3%、跌破前五日低点或持满五日，下一可卖开盘退出。</p>
      <p v-if="!breakout">取此前 750 个交易日内最近 20 笔同股同规则平仓，至少 8 笔、胜率 ≥ 50%、平均净收益 ≥ 0.25% 才标买卖。观察样本也计入后续统计。</p>
      <p>每笔独立按个人本金整手推演，买费万八、卖费万十三，未计滑点。历史条件通过仍可能亏损，不会给账户下单。</p>
    </details>
  </div>
</template>

<style scoped>
.timing { font-variant-numeric:tabular-nums }
h3 { display:flex; align-items:center; gap:7px; font-size:16px }
h3 svg,strong,summary { color:var(--accent) }
h3 small { margin-left:auto }
small,p { font-size:12px; color:var(--muted); line-height:1.65; font-weight:400 }
strong { display:block; margin:14px 0 5px; font-size:16px }
.proof { margin-top:10px; background:var(--tint); border-radius:6px; padding:9px 10px; font-size:12px }
.proof p { margin-top:4px }
.point .watch { background:var(--muted); color:var(--panel) }
h4 { display:flex; flex-wrap:wrap; gap:6px; justify-content:space-between; margin-top:14px; font-size:13px }
.point { display:grid; align-items:center; gap:3px 8px; grid-template-columns:auto 1fr auto; padding-top:10px; margin-top:10px; border-top:1px solid var(--border) }
.point span { border-radius:5px; width:21px; text-align:center; line-height:21px; font-size:12px; background:var(--accent); color:white }
.point .replay-label { width:auto; color:var(--accent); background:var(--soft); padding:1px 6px; font-weight:600 }
.replay-note { margin-top:6px }
.point .buy { background:var(--red) }
.point .sell { background:var(--down) }
.point small { grid-column:2/-1 }
details,.context-note { display:block; margin-top:12px }
summary { cursor:pointer }
details p { margin:6px 0 0 }
</style>
