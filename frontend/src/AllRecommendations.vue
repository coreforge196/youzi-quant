<script setup lang="ts">
/** 首名只控制模拟核验。研究命中独立计算，同码保留所有来源和原因。 */
import { computed, ref } from 'vue'
import { Search } from 'lucide-vue-next'
import PanelDialog from '@/PanelDialog.vue'
import GoldenWatch from '@/GoldenWatch.vue'
import DailyPicks from '@/DailyPicks.vue'
import DataList from '@/DataList.vue'
import SelectField from '@/SelectField.vue'
import { percent, tone } from '@/market'
import type { GoldenStock, OfficialStock, CoilWatch, FlowCandidate, FocusBoard, FocusStock, WaveMatch, WavePreview } from '@/flow'

const props = defineProps<{
  /** 已核验的收盘日与同批次的正式明细、研究名单。 */
  day:string
  rows:FlowCandidate[]
  waves:WavePreview
  /** 当天没有正式入选时的每日推荐。 */
  daily?:OfficialStock[]
  /** 独立观察全市场均线与金叉，允许切换流通盘和量能。 */
  golden?:GoldenStock[]
  goldenError?:string
  /** 关注顺序独立于模型原排名。 */
  focus?:FocusBoard
}>()
type Row = Pick<WaveMatch,'code'|'name'|'price'|'change'> & {
  official?:FlowCandidate
  study?:WaveMatch
  evidence?:FocusStock
}
const detail = ref<FocusStock>()
const query = ref('')
const method = ref('')
const scope = ref('official')
/** 只读名单。跨日更新和搜索不改动后端的试算顺序。 */
const weakRows = computed(() => props.rows
  .filter(row => row.weak_watch && row.state !== 'eligible')
  .sort((a, b) => (a.weak_watch?.position ?? Infinity) - (b.weak_watch?.position ?? Infinity)))
const weakShown = computed(() => weakRows.value.filter(row => (row.name + row.code).includes(query.value)))
const weakFields = {
  股票: (row: FlowCandidate) => row.name,
  收盘价: (row: FlowCandidate) => row.price,
  涨跌幅: (row: FlowCandidate) => row.change,
  行业上涨占比: (row: FlowCandidate) => row.sector,
  收盘位置: (row: FlowCandidate) => row.weak_watch?.location,
  上涨日成交额占比: (row: FlowCandidate) => row.weak_watch?.up_amount_share,
  周月试算: (row: FlowCandidate) => row.review_positive == null ? null : Number(row.review_positive)
}
const coils = computed(()=>(props.waves.coils ?? []).filter(row=>(row.name+row.code).includes(query.value)))
const coilFields = {
  股票:(row:CoilWatch)=>row.name,
  收盘价:(row:CoilWatch)=>row.price,
  涨跌幅:(row:CoilWatch)=>row.change,
  成交额:(row:CoilWatch)=>row.amount,
  较前五日高点回落:(row:CoilWatch)=>row.draw,
  较前五日均量:(row:CoilWatch)=>row.ratio,
  前十日强势天数:(row:CoilWatch)=>row.active
}
const merged = computed(()=>{
  const stocks = new Map<string,Row>()
  const eligible = props.rows.filter(r=>r.state==='eligible').sort((a,b)=>(a.rank??Infinity)-(b.rank??Infinity))
  for (const row of eligible) stocks.set(row.code,{...row,official:row})
  if (props.waves.ready) {
    for (const study of props.waves.items) {
      const stock = stocks.get(study.code)
      stocks.set(study.code,{...(stock ?? study),study})
    }
  }
  const ordered:Row[] = []
  for(const evidence of props.focus?.items ?? []) {
    const original = stocks.get(evidence.code)
    if(original || evidence.sustained) ordered.push({...(original??evidence),evidence})
    stocks.delete(evidence.code)
  }
  return [...ordered,...stocks.values()]
})
const groups = computed(()=>[
  {id:'official', label:props.daily?.length?'每日推荐':'正式入选', count:props.daily?.length || merged.value.filter(r=>r.official).length},
  ...(weakRows.value.length ? [{id:'weak', label:'弱市观察', count:weakRows.value.length}] : []),
  ...(props.golden || props.goldenError ? [{id:'golden',label:'金叉观察',count:props.golden?.filter(r=>!r.earlier).length ?? 0}] : []),
  ...(props.focus ? [{id:'active', label:'持续活跃', count:merged.value.filter(r=>r.evidence?.sustained).length}] : []),
  {id:'all', label:'研究总览', count:merged.value.length},
  {id:'study', label:'形态命中', count:merged.value.filter(r=>r.study).length},
  ...(props.waves.coils ? [{id:'coils', label:'缩量回踩', count:props.waves.coils.length}] : []),
  {id:'details', label:'初筛明细', count:props.rows.length}
])
const methods = ['潜龙蓄势','龙回头','主升引擎']
const selected = computed(()=>{
  const filtered = merged.value.filter(row=>
  (scope.value!=='active' || row.evidence?.sustained) && (scope.value!=='official' || row.official) && (scope.value!=='study' || row.study)
  && (!method.value || row.study?.models.includes(method.value))
  && (row.name+row.code).includes(query.value)
  )
  return scope.value==='official' ? filtered.sort((a,b)=>a.official!.rank!-b.official!.rank!) : filtered
})
function switchScope(id:string) {
  scope.value=id
  query.value=''
  method.value=''
}
function sources(row:Row) {
  return [row.evidence?.sustained?'持续活跃':'',row.official?'逆势补位':'',...(row.study?.models??[])].filter(Boolean).join(' · ')
}
function time(value:string) {
  return value.slice(5,16).replace('T',' ')
}
function ratio(value:number|null) {
  return value==null?'—':(value*100).toFixed(1)+'%'
}
const fields = computed(()=>{
  const base = {
  股票:(row:Row)=>row.name,
  收盘价:(row:Row)=>row.price,
  涨跌幅:(row:Row)=>row.change,
  }
  if(scope.value==='official') return {
    模型排名:(row:Row)=>row.official?.rank, ...base, 行业上涨:(row:Row)=>row.official?.sector,
    入选依据:(row:Row)=>row.official?.reason, 模拟买入:(row:Row)=>row.official?.rank
  }
  if(props.focus) return {
    ...base,
    观察结论:(row:Row)=>row.evidence?.grade,
    五日均额:(row:Row)=>row.evidence?.amount5,
    行业上涨:(row:Row)=>row.evidence?.breadth,
    近期消息:(row:Row)=>row.evidence?.article?.cue,
    来源及排名:sources
  }
  return {
  ...base,
  信号:(row:Row)=>row.official?'正式入选':'研究观察',
  来源及排名:sources,
  入选依据:(row:Row)=>row.official?.reason??row.study?.reason
  }
})
</script>

<template>
  <section class="recommendations" aria-label="收盘推荐">
    <div class="controls">
      <nav class="workspace-tabs" aria-label="推荐范围">
        <button v-for="g in groups" :key="g.id" :aria-pressed="scope===g.id" @click="switchScope(g.id)">
          {{ g.label }} <span>{{ g.count }}</span>
        </button>
      </nav>
      <template v-if="scope!=='details' && scope!=='golden'">
        <SelectField v-if="scope!=='official' && scope!=='coils' && scope!=='weak' && waves.ready">
          <select v-model="method" aria-label="研究形态">
            <option value="">全部形态</option>
            <option v-for="key in methods" :key="key" :value="key">{{ key }} · {{ waves.items.filter(r=>r.models.includes(key)).length }}</option>
          </select>
        </SelectField>
        <label><Search :size="15"/><input v-model.trim="query" type="search" aria-label="搜索推荐" placeholder="名称或代码"/></label>
      </template>
    </div>
    <slot v-if="scope==='details'"/>
    <template v-else-if="scope==='golden'">
      <p v-if="goldenError" role="alert">{{ goldenError }}</p>
      <GoldenWatch v-else-if="golden" :day="day" :rows="golden"/>
    </template>
    <template v-else-if="scope==='official' && daily?.length">
      <p>{{ day }} 收盘 · 仅供观察，未触发模拟买入。点击股票查看行情。</p>
      <DailyPicks :day="day" :rows="daily" :query="query"/>
    </template>
    <template v-else-if="scope==='weak'">
      <p>{{ day }} 收盘 · 主板上涨不足 30%，仅观察，不自动买入。行业上涨过半，个股逆势收涨且收在日内区间上半部，近 20 日上涨日成交额占比超过一半。</p>
      <p>收盘位置从当日最低价 0% 到最高价 100%。周月试算检验两项扣费净增长预测是否均为正。</p>
      <DataList label="弱市观察" :items="weakShown" :fields="weakFields" :identify="r=>r.code"
        :reset="day+query" mobile-sort empty="没有匹配的观察股">
        <template #股票="{row}">
          <a :href="'#quotes?code='+row.code+'&day='+day">{{ row.name }}<small>{{ row.code }}</small></a>
        </template>
        <template #收盘价="{row}">{{ row.price.toFixed(2) }}</template>
        <template #涨跌幅="{row}"><span :class="tone(row.change)">{{ percent(row.change*100) }}</span></template>
        <template #行业上涨占比="{row}">{{ ratio(row.sector) }}</template>
        <template #收盘位置="{row}">{{ ratio(row.weak_watch?.location ?? null) }}</template>
        <template #上涨日成交额占比="{row}">{{ ratio(row.weak_watch?.up_amount_share ?? null) }}</template>
        <template #周月试算="{row}">{{ row.review_positive == null ? '暂不可用' : row.review_positive ? '均为正' : '未同时为正' }}</template>
      </DataList>
    </template>
    <template v-else-if="scope==='coils'">
      <p v-if="!waves.coils" role="alert">本次回踩数据不可用。</p>
      <template v-else>
        <p>{{ day }} 收盘 · 按成交额排序。强势日指涨幅至少 3% 且成交额至少 1 亿元。回踩策略未通过回测，仅观察，不自动买入。</p>
        <DataList label="缩量回踩观察" :items="coils" :fields="coilFields" :identify="r=>r.code"
          :reset="day+query" mobile-sort :empty="query?'当前搜索无匹配股票':'当日没有符合条件的股票'">
          <template #股票="{row}">
            <a :href="'#quotes?code='+row.code+'&day='+day">{{ row.name }}<small>{{ row.code }}</small></a>
          </template>
          <template #收盘价="{row}">{{ row.price.toFixed(2) }}</template>
          <template #涨跌幅="{row}"><span :class="tone(row.change)">{{ percent(row.change*100) }}</span></template>
          <template #成交额="{row}">{{ row.amount.toFixed(2) }} 亿</template>
          <template #较前五日高点回落="{row}">{{ (row.draw*100).toFixed(2) }}%</template>
          <template #较前五日均量="{row}">{{ row.ratio.toFixed(2) }} 倍</template>
          <template #前十日强势天数="{row}">{{ row.active }} 天</template>
        </DataList>
      </template>
    </template>
    <template v-else>
      <p v-if="scope==='official'">{{ day }} 收盘 · 按逆势补位正式排名展示，只有第 1 名参与模拟核验，未成交不递补。</p>
      <p v-else-if="!waves.ready" role="alert">{{ waves.reason }}，形态名单暂不可用。</p>
      <p v-if="scope!=='official' && focus">
        {{ day }} 收盘 · 先看持续活跃与行业强度，结合近 72 小时标题排序。
        {{ focus.reports==null?'新闻读取失败':focus.latest?'最新收录报道发布于 '+time(focus.latest):'暂无报道' }}。
        仅正式第 1 名参与模拟核验。
      </p>
      <p v-else-if="scope!=='official' && waves.ready">活跃度暂不可用。仅正式第 1 名参与模拟核验。三种研究形态均未通过跨期验证，按模型分排序，仅供观察。同股合并展示。</p>
      <DataList :key="scope" :label="scope==='official'?'全部收盘推荐':'研究观察'" :items="selected" :fields="fields" :identify="r=>r.code"
        :reset="[scope,method,query].join('/')" mobile-sort
        :empty="query || method ? '当前筛选无匹配股票' : scope==='official'?'当日无正式入选，研究观察不参与买入':'该范围暂无命中，可查看初筛明细'">
        <template #模型排名="{row}"><b>第 {{ row.official?.rank }} 名</b></template>
        <template #模拟买入="{row}">{{ row.official?.rank===1?'首名核验':'仅展示' }}</template>
        <template #股票="{row}">
          <a :href="'#quotes?code='+row.code+'&day='+day">{{ row.name }}<small>{{ row.code }}</small></a>
        </template>
        <template #收盘价="{row}">{{ row.price.toFixed(2) }}</template>
        <template #涨跌幅="{row}"><span :class="tone(row.change)">{{ percent(row.change*100) }}</span></template>
        <template #观察结论="{row}">
          <b :class="{official:row.evidence?.sustained && row.evidence.grade!=='风险待核'}">{{ row.evidence?.grade ?? '未核验' }}</b>
          <small v-if="row.evidence">近 5 日强势 {{ row.evidence.active5 }} 次</small>
        </template>
        <template #五日均额="{row}">
          <template v-if="row.evidence">{{ row.evidence.amount5.toFixed(2) }} 亿<small>上涨日占 {{ ratio(row.evidence.up_share) }}</small></template>
        </template>
        <template #行业上涨="{row}">
          {{ ratio(scope==='official'?row.official?.sector??null:row.evidence?.breadth??null) }}<small>{{ row.evidence?.industry || '行业未知' }}</small>
        </template>
        <template #近期消息="{row}">
          <template v-if="row.evidence?.article">
            {{ row.evidence.article.scope }} · {{ row.evidence.article.cue }}
            <small>{{ row.evidence.article.source }} · {{ time(row.evidence.article.published) }}</small>
          </template>
          <span v-else>{{ focus?.reports==null?'数据缺失':'未匹配' }}</span>
        </template>
        <template #信号="{row}"><b :class="{official:row.official}">{{ row.official?'正式入选':'研究观察' }}</b></template>
        <template #来源及排名="{row}">
          <div v-if="row.evidence?.sustained">持续活跃</div>
          <div v-if="row.official">逆势补位 · 第 {{ row.official.rank }} 名</div>
          <div v-if="row.study">{{ row.study.models.join('、') }} · 研究第 {{ row.study.rank }} 名</div>
        </template>
        <template #入选依据="{row}">
          <div v-if="row.official?.setup"><b>{{ row.official.setup }}</b></div>
          <div v-if="row.official">{{ row.official.reason }}</div>
          <div v-if="scope!=='official' && row.study">{{ row.study.reason }}</div>
        </template>
        <template #actions="{row}">
          <button v-if="row.evidence" class="chart-link" @click="detail=row.evidence">看依据</button>
          <a class="chart-link" :href="'#quotes?code='+row.code+'&day='+day">看 K 线</a>
        </template>
      </DataList>
    </template>
    <PanelDialog v-if="detail && focus" :title="detail.name+' · '+detail.grade" @close="detail=undefined">
      <div class="evidence">
        <strong>{{ detail.reason }}</strong>
        <div v-for="row in merged.filter(r=>r.code===detail?.code)" :key="row.code">
          <p v-if="row.official">{{ row.official.reason }}</p>
          <p v-if="row.study">{{ row.study.reason }}</p>
        </div>
        <h3>资金活跃度 · {{ day }} 收盘</h3>
        <p>近 5 日日均成交 {{ detail.amount5.toFixed(2) }} 亿元，{{ detail.liquid_days }} 天成交过亿，上涨日占成交额 {{ ratio(detail.up_share) }}。</p>
        <p>近 20 日有 {{ detail.active20 }} 天涨幅达到 3% 且成交过亿，其中近 5 日 {{ detail.active5 }} 天。近 15 日有 {{ detail.bursts }} 次放量强势。</p>
        <p>近 20 日活跃营业部公开买入榜{{ detail.public_buy_days==null?'资料不全':'出现 '+detail.public_buy_days+' 天' }}。成交额和上榜次数无法确认净流入或具体游资持仓。</p>
        <h3>{{ detail.industry || '行业未知' }} · 上涨 {{ ratio(detail.breadth) }}</h3>
        <p>主板上涨 {{ ratio(focus.market) }}，行业近 20 日涨幅排名 {{ detail.rank??'—' }} / {{ detail.size }}。行业快照 {{ focus.vintage??'缺失' }}。</p>
        <h3>近 72 小时新闻 · 截至 {{ time(focus.at) }}</h3>
        <template v-if="detail.article">
          <a v-if="detail.article.link.startsWith('https://')" :href="detail.article.link" target="_blank" rel="noopener noreferrer">{{ detail.article.title }} ↗</a>
          <p v-else>{{ detail.article.title }}</p>
          <p>{{ detail.article.source }} · {{ detail.article.scope }} · {{ detail.article.cue }}<br>发布 {{ time(detail.article.published) }} · 收录 {{ time(detail.article.first_seen) }}</p>
        </template>
        <p v-else>{{ focus.reports==null?'新闻读取失败。':'本地 '+focus.reports+' 条去重报道中未匹配到相关标题。' }}</p>
        <small>按查看时的标题关键词匹配，优先展示风险，行业消息不能证明公司受益。动态观察未验证收益，不会触发模拟买入。</small>
      </div>
    </PanelDialog>
  </section>
</template>

<style scoped>
.controls nav.workspace-tabs { margin:0 }
.controls input[type=search] { border:1px solid var(--border); border-radius:7px; background:var(--panel) }
.controls,label { display:flex; align-items:center; gap:10px }
.controls { padding:14px 18px 8px; flex-wrap:wrap }
.controls nav { flex:1; flex-wrap:wrap; min-width:min(100%,430px) }
.controls label { position:relative; color:var(--muted) }
.controls label svg { position:absolute; left:10px }
.controls input { width:160px; padding-left:31px }
.recommendations>p { padding:4px 20px 14px; color:var(--muted); font-size:12px; line-height:1.6 }
.recommendations>p[role=alert],b { color:var(--amber) }
b.official { color:var(--accent) }
small { display:block; color:var(--muted); margin-top:3px }
.evidence { line-height:1.8; font-size:14px }
.evidence h3 { margin:14px 0 4px; font-size:14px }
.evidence strong,.evidence a { color:var(--accent) }
.evidence p { margin:4px 0 }
button.chart-link { background:var(--panel); color:var(--accent); margin-right:6px; font:inherit }
.recommendations :deep(td[data-field="行业上涨"]) small { max-width:130px; white-space:normal }
.chart-link { display:inline-block; border:1px solid var(--border); border-radius:6px; padding:5px 9px }
.recommendations :deep(td[data-field="入选依据"]) { min-width:220px; white-space:normal; line-height:1.7 }
.recommendations :deep(td[data-field="来源及排名"]) { min-width:120px; white-space:normal; line-height:1.7 }
@media(max-width:600px) {
  .controls input { width:145px }
  .recommendations :deep(table[aria-label="全部收盘推荐"] thead) { display:none }
  .recommendations :deep(table[aria-label="全部收盘推荐"] tr) { display:grid; grid-template-columns:1fr 1fr 1fr; padding:12px; border-top:1px solid var(--border) }
  .recommendations :deep(table[aria-label="全部收盘推荐"] td) { padding:5px; border:0; text-align:left; white-space:normal }
  .recommendations :deep(td[data-field="来源及排名"]),.recommendations :deep(td[data-field="入选依据"]) { grid-column:1/-1 }
  .recommendations :deep(table[aria-label="全部收盘推荐"] td:last-child) { grid-column:1/-1; justify-self:start }
}
</style>
