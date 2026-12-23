<script setup lang="ts">
/** 显示同股历史相似窗口，所有统计都受当前选定的日线日期约束。 */
import { computed } from 'vue'
import { percent } from '@/market'
import OutlookHistory from '@/OutlookHistory.vue'
import { useOutlook } from '@/useOutlook'
const props = defineProps<{code:string, day:string, held?:number, pending?:boolean, basis?:number}>()
const { report, error } = useOutlook(props)
const checkpoint = computed(() => [1,2,3].find(n => n > (props.held ?? 0)))
</script>

<template>
  <div class="outlook">
    <p v-if="error">{{ error }}</p>
    <p v-else-if="!report">正在核对历史窗口…</p>
    <template v-else>
      <div v-if="report.entry && held==null && !pending" role="region" class="entry" aria-label="短线买点预判">
        <h3>短线买点预判 · {{ report.entry.pause ? '暂缓观察' : '等待收盘突破' }}</h3>
        <p>{{ code }} · 截至 {{ report.day }} 收盘 {{ report.close.toFixed(2) }} 元</p>
        <p v-if="report.entry.pause" class="extended">{{ report.entry.pause }}，暂不给出突破价。</p>
        <template v-else>
          <div class="levels">
            <span>收盘达到 <b>{{ report.entry.trigger.toFixed(2) }} 元</b></span>
            <span>较当日收盘还差 <b>{{ report.entry.gap.toFixed(2) }}%</b></span>
            <span>先收盘跌破 <b>{{ report.entry.invalid.toFixed(2) }} 元</b> 失效</span>
          </div>
          <p>突破价取近 5 日最高收盘加 0.01 元。未来 3 个交易日内未确认，本次预判到期。</p>
          <template v-if="report.entry.rates.length">
            <div class="indicators">
              <div v-for="rate in report.entry.rates" :key="rate.days">
                {{ rate.days===1?'下一交易日':rate.days+' 日内' }}确认
                <b>{{ rate.percent.toFixed(1) }}% · {{ rate.hits }}/{{ report.samples }} 次</b>
                全部样本 {{ rate.baseline.toFixed(1) }}%
              </div>
            </div>
            <p>同股历史相似形态的累计确认比例，不代表盈利概率。盘中触发另看两轮报价，预判不会下单。</p>
          </template>
          <p v-else>相似样本不足 20 次，仅列观察条件，暂不估计确认比例。</p>
        </template>
      </div>
      <p v-if="report.adjusted?.length">{{ report.adjusted.join('、') }} 有除权记录，短线指标按参考昨收衔接，K 线保留原价。</p>
      <h3>{{ code }} · 短线走势与退出观察</h3>
      <div v-if="report.trend" class="indicators">
        <div><span>持有观察</span><b>{{ report.weak?'退出复核':report.close>=report.trend.ma20?'趋势保持':'趋势偏弱' }}</b></div>
        <div><span>近 5 日 / 20 日</span><b>{{ percent(report.trend.r5) }} / {{ percent(report.trend.r20) }}</b></div>
        <div><span>5 日 / 20 日均线</span><b>{{ report.trend.ma5.toFixed(2) }} / {{ report.trend.ma20.toFixed(2) }}</b></div>
        <div><span>前 20 日收盘高点</span><b>{{ report.trend.pressure.toFixed(2) }} 元</b></div>
        <div><span>成交量 / 此前五日均量</span><b>{{ report.trend.volume.toFixed(2) }} 倍</b></div>
      </div>
      <p v-if="report.trend?.extended.length" class="extended">已有明显涨幅 · {{ report.trend.extended.join('，') }}。不符合启动前观察的涨幅限制。</p>
      <p v-if="basis && basis>0">按输入成本 {{ basis.toFixed(2) }} 元计算，截止日收盘浮动 {{ percent((report.close/basis-1)*100) }}，未扣卖出费用。</p>
      <p>截至 {{ report.day }} 收盘 {{ report.close.toFixed(2) }} 元，近五日{{ report.rising?'持平或上涨':'下跌' }}，{{ report.above?'不低于':'低于' }}五日均线。</p>
      <h3>历史相似走势</h3>
      <OutlookHistory :report="report"/>
      <p class="decision">
        <b v-if="pending">盘中成交待结算，下一交易日起复核。</b>
        <b v-else-if="report.weak">已触及退出观察条件，复核下一可交易日的模拟卖出。</b>
        <b v-else-if="held!=null">{{ checkpoint ? '已过 '+held+' 个交易日，第 '+checkpoint+' 日复核。' : '已满三个交易日，短线观察期结束，重新评估持仓。' }}</b>
        <b v-else>模拟建仓后第 1 至 3 个交易日逐日复核。</b>
        收盘跌破此前五日低点 {{ report.support.toFixed(2) }} 元，或连续两日低于五日均线时关注退出。此项技术观察仅供参考，模拟退出按持仓计划执行。
      </p>
    </template>
  </div>
</template>

<style scoped>
.outlook { padding:16px; border-top:1px solid var(--border); color:var(--muted); font-size:13px; line-height:1.75; min-width:0 }
h3 { margin:0; color:var(--ink); font-size:15px }
p { margin:7px 0 }
.entry { border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:14px }
.levels { display:flex; flex-wrap:wrap; gap:4px 20px; color:var(--ink) }
.levels b { font-size:16px; font-variant-numeric:tabular-nums }
.levels span:first-child b { color:var(--accent) }
.decision { padding:10px 12px; border-radius:7px; background:var(--tint); color:var(--nav) }
.indicators { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr)); gap:8px; margin:10px 0 }
.indicators div { background:var(--tint); padding:10px 12px; border-radius:7px }
.indicators b { display:block; font-size:14px; color:var(--ink) }
.extended { color:var(--amber); font-weight:600 }
.decision b { color:var(--accent) }

</style>
