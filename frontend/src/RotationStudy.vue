<script setup lang="ts">
/** 账户收益、信号日研究与模型对照入口。 */
import { computed, ref, watch } from 'vue'
import SelectField from '@/SelectField.vue'
import StrategyReview, {type Selection} from '@/StrategyReview.vue'
import type { Boards } from '@/BoardMonth.vue'
import DataList from '@/DataList.vue'
import { percent } from '@/market'
import WeeklyAccount, { type AccountReport } from '@/WeeklyAccount.vue'

interface Candidate {
  code:string
  sector:string
  topic:string|null
  price:number
  pressure:number
  ratio:number
  leader:boolean
  peers?:number
  indicators?:{k:number,d:number,j:number,dif:number,dea:number,macd:number}|null
  expiry?:number
  expiry_ta?:number
  blend?:number
  technical?:number
  direction?:number
  joint?:boolean
  short1?:number
  short3?:number
  daily_basic?:number
  daily_model?:number
  consensus?:boolean
  basic?:number
  model?:number
  selected?:boolean
  factor?:string
  contribution?:number
}
interface Topic {
  name:string
  count:number
  prior:number|null
  rank:number
  state:string
  excess:number
  mean:number
  share:number
  vintage:string
  evidence:{positive:boolean, risk:boolean, title:string, seen:string}|null
}
export interface RotationReport extends AccountReport {
  selection?:Selection
  boards?:Boards|null
  total:number
  leaders:number
  confirmed:number
  technical?:{
    first:string
    last:string
    total:number
    valid:number
    features:string[]
    folds:{start:string,train:number,short:number,last_label:string|null,test:number}[]
  }
  daily?:{day:string,train:number,last_label:string|null,selected:number,rounds:number,
    horizons?:{hold:number,train:number,selected:number,last_label:string}[]}
  coverage:number
  first:string|null
  topics:Topic[]
  candidates:Candidate[]
  features:string[]
  folds:{start:string,train:number,last_label:string|null,test:number,selected:number}[]
}
const props=defineProps<{report:RotationReport}>()
const panels = computed(() => props.report.selection
  ? ['历史优选', '账户回测', '收盘信号']
  : ['账户回测', '收盘信号'])
const panel = ref(panels.value[0])
const sections=computed(()=>{
  const tabs=['季度模型','题材轮动','分季训练']
  if (props.report.selection) tabs.unshift('五日到期')
  if (props.report.technical) tabs.unshift('历史指标')
  if (props.report.daily) tabs.unshift('逐日双模型')
  return tabs
})
const technicalFolds=computed(()=>[...(props.report.technical?.folds??[])].reverse())
const section = ref(sections.value[0])
watch(panels, choices => { if (!choices.includes(panel.value)) panel.value = choices[0] })
watch(sections, choices => { if (!choices.includes(section.value)) section.value = choices[0] })
const folds=computed(()=>[...props.report.folds].reverse())
const end=computed(()=>props.report.days.at(-1))
function leadership(r:Candidate) {
  if (!r.leader) return r.topic?'未领先':'—'
  return r.peers===1?'仅 1 只候选':`同组 ${r.peers} 只中领先`
}
function news(topic:Topic) {
  if (topic.evidence?.risk) return '有风险'
  if (topic.evidence?.positive) return '积极措辞'
  return '无佐证'
}
</script>

<template>
  <div class="panels">
    <div class="periods" role="group" aria-label="启动与轮动">
      <button v-for="name in panels" :key="name" :aria-pressed="panel===name" @click="panel=name">{{ name }}</button>
    </div>
    <a href="#models">查看模型对照</a>
  </div>
  <StrategyReview v-if="panel==='历史优选' && report.selection" :selection="report.selection" :report="report"/>
  <WeeklyAccount v-else-if="panel==='账户回测'" :report="report" :preferred="report.selection?.focus?.strategy" rotation/>
  <section v-else class="research">
    <div class="actions">
      <h3>收盘研究 · {{ end }}</h3>
      <SelectField>
        <select v-model="section" aria-label="收盘研究内容">
          <option v-for="name in sections" :key="name" :value="name">{{ name }}</option>
        </select>
      </SelectField>
    </div>
    <template v-if="report.daily && section==='逐日双模型'">
      <p>最近 500 个交易日内已退出 {{ report.daily.train }} 笔，最后退出标签 {{ report.daily.last_label??'暂无' }}。历史滚动窗口 {{ report.daily.rounds }} 个，本次双模型入组 {{ report.daily.selected }} 只。</p>
      <p>五日量价和情绪题材两项预计单笔净收益均超过 0.50% 时，按较低的预测值取前三只。</p>
      <p v-if="report.daily.horizons">1、3、5 日指买入后计划退出的交易日，各自独立训练。<span v-for="w in report.daily.horizons" :key="w.hold">{{ w.hold }} 日情绪题材模型训练 {{ w.train }} 笔，入组 {{ w.selected }} 只。 </span></p>
      <DataList label="逐日模型候选" :items="report.candidates" :identify="r=>r.code" :reset="end"
        empty="当日没有符合启动前形态的股票"
        :fields="{代码:r=>r.code,收盘:r=>r.price,压力:r=>r.pressure,强势题材:r=>r.topic,组内表现:leadership,一日情绪:r=>r.short1,三日情绪:r=>r.short3,五日情绪:r=>r.daily_model,五日量价:r=>r.daily_basic,双模型确认:r=>r.consensus==null?'—':r.consensus?'入组':'未入组'}">
        <template #收盘="{row}">{{ row.price.toFixed(2) }}</template>
        <template #压力="{row}">{{ row.pressure.toFixed(2) }}</template>
        <template #一日情绪="{row}">{{ percent(row.short1??null) }}</template>
        <template #三日情绪="{row}">{{ percent(row.short3??null) }}</template>
        <template #五日量价="{row}">{{ percent(row.daily_basic??null) }}</template>
        <template #五日情绪="{row}">{{ percent(row.daily_model??null) }}</template>
      </DataList>
    </template>
    <template v-else-if="report.selection && section==='五日到期'">
      <p>用买入后第 5 个交易日到期的净收益训练，停牌或跌停顺延。最近 500 个交易日内有 {{ report.selection.window.train }} 笔已退出样本，最近退出日 {{ report.selection.window.last_label }}。</p>
      <p>到期回归使用量价和情绪题材，双指标再加入 KDJ 和 MACD。融合取二者均值。各组按预计净收益超过 0.50% 取前三，报价和持仓仍可能阻止成交。</p>
      <DataList label="五日到期候选" :items="report.candidates" :identify="r=>r.code" :reset="end"
        empty="当日没有符合启动前形态的股票"
        :fields="{代码:r=>r.code,收盘:r=>r.price,到期回归:r=>r.expiry,到期双指标:r=>r.expiry_ta,到期融合:r=>r.blend}">
        <template #收盘="{row}">{{ row.price.toFixed(2) }}</template>
        <template #到期回归="{row}">{{ percent(row.expiry??null) }}</template>
        <template #到期双指标="{row}">{{ percent(row.expiry_ta??null) }}</template>
        <template #到期融合="{row}">{{ percent(row.blend??null) }}</template>
      </DataList>
    </template>
    <template v-else-if="report.technical && section==='历史指标'">
      <p>KDJ（9、3、3）和 MACD（12、26、9）只使用截至信号日的最近 120 根日线，按参考昨收衔接价格。连续不足 60 根时指标留空。</p>
      <DataList label="历史指标与模型评分" :items="report.candidates" :identify="r=>r.code" :reset="end"
        empty="当日没有符合启动前形态的股票"
        :fields="{代码:r=>r.code,K:r=>r.indicators?.k,D:r=>r.indicators?.d,J:r=>r.indicators?.j,DIF:r=>r.indicators?.dif,DEA:r=>r.indicators?.dea,MACD柱:r=>r.indicators?.macd,双指标五日净收益预估:r=>r.technical,方向分:r=>r.direction,逐日联合筛选:r=>r.joint==null?'—':r.joint?'入组':'未入组'}">
        <template #K="{row}">{{ row.indicators?.k.toFixed(2)??'—' }}</template>
        <template #D="{row}">{{ row.indicators?.d.toFixed(2)??'—' }}</template>
        <template #J="{row}">{{ row.indicators?.j.toFixed(2)??'—' }}</template>
        <template #DIF="{row}">{{ row.indicators?.dif.toFixed(4)??'—' }}</template>
        <template #DEA="{row}">{{ row.indicators?.dea.toFixed(4)??'—' }}</template>
        <template #MACD柱="{row}">{{ row.indicators?.macd.toFixed(4)??'—' }}</template>
        <template #双指标五日净收益预估="{row}">{{ percent(row.technical??null) }}</template>
        <template #方向分="{row}">{{ row.direction?.toFixed(3)??'—' }}</template>
      </DataList>
      <p>五日净收益由扩展历史双指标模型估算。逐日联合筛选另用五日情绪预测超过 0.50%、方向分超过 0.5 的候选，按情绪预测取前三只。方向分未经校准，不能直接当作胜率。</p>
      <h4>季度训练样本对照</h4>
      <p>{{ report.technical.first }} 至 {{ report.technical.last }} 共 {{ report.technical.total }} 条形态信号，{{ report.technical.valid }} 条指标完整。扩展组使用 2010 年起的历史库，按季重训，与 2021 年起的原季度组统一从 2024 年开始回测。原有模型的训练窗口保持不变。</p>
      <DataList label="扩展历史分季训练" :items="technicalFolds" :identify="r=>r.start" :reset="end"
        :fields="{季度起点:r=>r.start,最后退出标签:r=>r.last_label,原组样本:r=>r.short,扩展组样本:r=>r.train,新增样本:r=>r.train-r.short,预测期候选:r=>r.test}"/>
    </template>
    <template v-else-if="section==='季度模型'">
      <p>两列预测均为标准费用下的单笔净收益估计。情绪题材模型取预测超过 0.50% 的前三只，SHAP 列显示影响最大的因素及贡献百分点。</p>
      <DataList label="启动前候选" :items="report.candidates" :identify="r=>r.code" :reset="end"
        empty="当日没有符合启动前形态的股票"
        :fields="{代码:r=>r.code,收盘:r=>r.price,压力:r=>r.pressure,缩量比:r=>r.ratio,强势题材:r=>r.topic,组内表现:leadership,量价预测:r=>r.basic,情绪题材预测:r=>r.model,模型入组:r=>r.selected==null?'—':r.selected?'入组':'未入组',主要因素:r=>r.factor,SHAP贡献:r=>r.contribution}">
        <template #代码="{row}"><b :title="row.sector">{{ row.code }}</b></template>
        <template #收盘="{row}">{{ row.price.toFixed(2) }}</template>
        <template #压力="{row}">{{ row.pressure.toFixed(2) }}</template>
        <template #缩量比="{row}">{{ (row.ratio*100).toFixed(1) }}%</template>
        <template #量价预测="{row}">{{ percent(row.basic??null) }}</template>
        <template #情绪题材预测="{row}">{{ percent(row.model??null) }}</template>
        <template #SHAP贡献="{row}">{{ row.contribution?.toFixed(3)??'—' }}</template>
      </DataList>
    </template>
    <template v-else-if="section==='题材轮动'">
      <p>按行业分类{{ report.topics[0]?'（快照 '+report.topics[0].vintage+'）':'' }}估算题材表现。近三日平均涨幅超过主板且排名前三，当日均涨幅为正、上涨占比至少 60% 才算强势。</p>
      <p>回放期内累计 {{ report.total }} 条形态信号，{{ report.leaders }} 条组内领先，{{ report.confirmed }} 条获新闻佐证。新闻可用 {{ report.coverage }} 个交易日{{ report.first?'，始于 '+report.first:'' }}。缺少报道时不作确认。</p>
      <DataList label="题材强度排名" :items="report.topics" :identify="r=>r.name" :reset="end"
        :fields="{题材:r=>r.name,当前排名:r=>r.rank,上日排名:r=>r.prior,状态:r=>r.state,样本数:r=>r.count,三日平均超额:r=>r.excess,当日均涨幅:r=>r.mean,上涨占比:r=>r.share,新闻线索:news}">
        <template #三日平均超额="{row}">{{ percent(row.excess) }}</template>
        <template #当日均涨幅="{row}">{{ percent(row.mean) }}</template>
        <template #上涨占比="{row}">{{ row.share.toFixed(1) }}%</template>
        <template #新闻线索="{row}"><span :title="row.evidence?.title">{{ news(row) }}</span></template>
      </DataList>
    </template>
    <template v-else>
      <p>只用季度开始前实际退出的交易训练，入组数量按情绪题材模型统计。模型同名额原序组按同日入组数从形态排序中取股。</p>
      <p>模型输入包括{{ report.features.join('、') }}。</p>
      <DataList label="启动前分季训练" :items="folds" :identify="r=>r.start" :reset="end"
        :fields="{季度起点:r=>r.start,最后退出标签:r=>r.last_label,训练样本:r=>r.train,预测期候选:r=>r.test,模型入组:r=>r.selected}"/>
    </template>
  </section>
</template>

<style scoped>
.research { border-top:1px solid var(--border) }
.panels { display:flex; gap:12px; align-items:center; flex-wrap:wrap; justify-content:space-between; padding:12px 18px }
.panels a { font-size:13px }
.periods { flex-wrap:wrap }
.actions { display:flex; align-items:center; flex-wrap:wrap; gap:8px; padding:16px 18px }
h4 { margin:18px 18px 8px; font-size:14px }
h3 { font-size:16px; margin:0 auto 0 0 }
p { margin:0 18px 12px; color:var(--muted); font-size:13px; line-height:1.75 }
</style>
