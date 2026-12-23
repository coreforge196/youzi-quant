<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
/** 候选批次和模拟账户分别按自己的收盘日分析，不把回放持仓并入当晚名单。 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { api } from '@/market'
import type { OfficialList } from '@/flow'
import { pattern } from '@/patterns'
import { type Account, type Wallet } from '@/paper'
import DataList from '@/DataList.vue'
import TrendLine from '@/TrendLine.vue'
import MarketChart from '@/MarketChart.vue'

const props = defineProps<{ official?:OfficialList }>()
defineEmits<{ simulate:[code:string,day:string,account?:number] }>()
const accounts = ref<Wallet[]>([])
const selected = ref(0)
const wallet = ref<Account>()
const message = ref('')
const filter = ref('全部')
const focus = ref('')
const detail = ref<HTMLElement>()
async function showChart(code:string) {
  focus.value = focus.value===code ? '' : code
  await nextTick()
  detail.value?.scrollIntoView({block:'nearest'})
}
const day = computed(() => selected.value ? wallet.value?.day : props.official?.day)
const scope = computed(() => selected.value ? '账户'+selected.value : props.official?.day)
const items = computed(() => {
  const raw = selected.value ? (wallet.value?.holdings ?? []).map(h => ({
    name:h.name, code:h.code, price:h.close/100, values:h.closes
  })) : (props.official?.items ?? []).map(p => ({
    name:p.name, code:p.code, price:p.price, values:p.closes ?? []
  }))
  return raw.map(p => ({ ...p, shape:pattern(p.values) }))
})
const groups = ['全部','买点观察','卖点预警','继续观察','数据不足']
const grouped = computed(() => groups.map(name => ({
  name, rows:items.value.filter(p => name==='全部' || (p.shape?.signal ?? '数据不足')===name)
})))
const visible = computed(() => grouped.value.find(g=>g.name===filter.value)!.rows)
type ReviewItem = typeof items.value[number]
const fields = {
  股票:(r:ReviewItem)=>r.name,
  收盘:(r:ReviewItem)=>r.price,
  近期走势:(r:ReviewItem)=>r.values.length ? r.price/r.values[0] : null,
  形态:(r:ReviewItem)=>r.shape?.name,
  信号:(r:ReviewItem)=>r.shape?.signal,
  次日条件:(r:ReviewItem)=>r.shape?.trigger
}
onMounted(async () => {
  try { accounts.value = (await api<{accounts:Wallet[]}>('paper')).accounts }
  catch { message.value = '模拟账户读取失败' }
})
watch(selected, async (id,_,cleanup) => {
  let stale = false
  cleanup(()=>{stale=true})
  wallet.value = undefined
  message.value = ''
  if (!id) return
  try {
    const result = await api<Account>('paper/'+id)
    if (!stale) wallet.value = result
  } catch { if (!stale) message.value='持仓读取失败' }
})
watch(scope,()=>{ filter.value='全部'; focus.value='' })
watch(filter,()=>{ focus.value='' })
</script>

<template>
  <section>
    <div class="list-filters">
      <SelectField>
        <select aria-label="研判范围" v-model.number="selected">
          <option :value="0">{{ official?.daily?'每日推荐 · 仅观察':'逆势补位 · 正式入选' }}</option>
          <option v-for="a in accounts" :key="a.id" :value="a.id">模拟持仓 {{ a.id }} · {{ a.day }}</option>
        </select>
      </SelectField>
      <span v-if="!selected">{{ day ?? '等待核验' }}</span>
      <button v-for="g in grouped" :key="g.name" :aria-pressed="filter===g.name" @click="filter=g.name">{{ g.name }} {{ g.rows.length }}</button>
    </div>
    <p v-if="message" class="notice warn">{{ message }}</p>
    <DataList label="盘后研判" :items="visible" :fields="fields" :identify="r=>r.code" :reset="String(scope)+filter"
      :empty="selected && !items.length ? '该账户暂无持仓' : '该组没有匹配股票'">
      <template #股票="{row}"><strong>{{ row.name }}</strong> {{ row.code }}</template>
      <template #收盘="{row}">{{ row.price.toFixed(2) }}</template>
      <template #近期走势="{row}"><div class="spark"><TrendLine :prices="row.values"/></div></template>
      <template #信号="{row}"><b :class="row.shape?.signal==='买点观察'?'up':row.shape?.signal==='卖点预警'?'down':''">{{ row.shape?.signal ?? '数据不足' }}</b></template>
      <template #次日条件="{row}"><div class="scenario">{{ row.shape?.scenario ?? '缺少 20 根有效行情' }}</div></template>
      <template #actions="{row}">
        <button @click="showChart(row.code)">{{ focus===row.code?'收起':'看形态' }}</button>
        <a v-if="!selected && day" :href="'#quotes?code='+row.code+'&day='+day">个股行情</a>
        <button v-else-if="selected && day" @click="$emit('simulate',row.code,day,selected)">模拟盘</button>
      </template>
    </DataList>
  </section>
  <section v-if="focus && day" ref="detail">
    <div class="list-filters"><h2>{{ items.find(p=>p.code===focus)?.name }} · {{ day }}</h2>
      <a v-if="!selected" href="#screener">查看选股依据</a>
    </div>
    <MarketChart batch="archive" :day="day" :code="focus"/>
  </section>
  <footer>形态观察不改变逆势补位排名。次日条件需等次日收盘确认，确认后最早再下一交易日模拟成交。卖点预警仅对持仓有退出意义。规则尚未做样本外验证。</footer>
</template>

<style scoped>
.list-filters button { padding:7px 10px; border-radius:6px; color:var(--muted) }
.list-filters button:hover,.list-filters button[aria-pressed=true] { color:var(--accent); background:var(--soft) }
.spark { width:78px; margin-left:auto }
.scenario { min-width:210px; max-width:350px; white-space:normal; text-align:left; line-height:1.6 }
td button+button { margin-left:6px }
section+section { margin-top:14px }
</style>
