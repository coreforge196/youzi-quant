<script setup lang="ts">
/** 展示逐年验证和真实资金约束下的对照，研究结果不连接买卖操作。 */
import { computed, ref, watch } from 'vue'
import { api, percent, type Status } from '@/market'
import DataList from '@/DataList.vue'
import SelectField from '@/SelectField.vue'
import ModelShortlist, {type Shortlist} from '@/ModelShortlist.vue'
import EmaStudy, {type EmaReport} from '@/EmaStudy.vue'
import BoardMonth from '@/BoardMonth.vue'
import RotationStudy from '@/RotationStudy.vue'
import WeeklyAccount from '@/WeeklyAccount.vue'
import FullModelReport, { type FullReport } from '@/FullModelReport.vue'

interface Metrics {
  closed:number
  total:number
  win:number|null
  payoff:number|null
  drawdown:number
}
interface Group extends Metrics {
  strategy:string
  stress:boolean
  annual:number
  skipped:number
  remaining:number
  goals?:{passed:boolean}
  yearly:(Metrics & {year:string})[]
}
interface Fold {year:string, train:number,last_label:string,test:number,passed:number}
interface Report {
  full?:FullReport
  created:string
  start:string
  end:string
  capital:number
  threshold:number
  version:string
  recent?:{start:string,end:string,days:number,samples:number,completed:number,results:Group[]}|null
  features:string[]
  train:number
  last_label:string
  results:Group[]
  folds:Fold[]
}
interface Observation {
  name:string
  code:string
  rank:number
  score:number
  extended:boolean
  factor:string
  contribution:number
}
interface Result { shortlist?:Shortlist|null, ema?:EmaReport|null, report:Report|null, day?:string, observations:Observation[] }
const props=defineProps<{status:Status,running:boolean}>()
defineEmits<{train:[]}>()
const result=ref<Result>()
const error=ref('')
const report=computed(()=>result.value?.report)
const job=computed(()=>props.status.jobs.find(j=>j.kind==='train'))
type ReportKey = 'shortlist'|'account'|'rotation'|'pool'|'original'|'boards'|'ema'
const view = ref<ReportKey>('rotation')
const originalTab = ref('组合对照')
const originalTabs = computed(() => report.value?.recent
  ? ['组合对照', '逐年验证', '新增交易日', '收盘评分']
  : ['组合对照', '逐年验证', '收盘评分'])
const stress=ref(false)
const groups=computed(()=>report.value?.results.filter(r=>r.stress===stress.value)??[])
const recentGroups=computed(()=>report.value?.recent?.results.filter(r=>r.stress===stress.value)??[])
const model=computed(()=>groups.value.find(g=>g.strategy==='模型筛选'))
const folds=computed(()=>report.value?.folds.map(f=>({...f,metrics:model.value?.yearly.find(y=>y.year===f.year)}))??[])
watch([()=>job.value?.id,()=>job.value?.state],async(_,__,cleanup)=>{
  let stale=false
  cleanup(()=>{stale=true})
  try {
    const response=await api<Result>('study/model')
    if(!stale) {
      const full = response.report?.full
      const available: Record<ReportKey, boolean> = {
        shortlist: !!response.shortlist, account: !!full?.account, rotation: !!full?.rotation,
        pool: !!full, original: true, boards: !!full?.rotation && 'boards' in full.rotation, ema: !!response.ema
      }
      if (!result.value?.report || !available[view.value]) {
        const defaults: ReportKey[] = ['shortlist', 'rotation', 'account', 'pool']
        view.value = defaults.find(key => available[key]) ?? 'original'
      }
      result.value=response
      if (!originalTabs.value.includes(originalTab.value)) originalTab.value = '组合对照'
      error.value=''
    }
  } catch(e) { if(!stale) error.value=String(e) }
},{immediate:true})
</script>

<template>
  <section class="model">
    <div class="actions">
      <h2>模型训练与验证</h2>
      <a href="#researchTasks">自动训练{{ status.training?.enabled?'已开启':'已关闭' }}</a>
      <a href="#logs?kind=train">训练日志</a>
      <button class="primary" :disabled="running" @click="$emit('train')">{{ job?.state==='running'?'训练中…':'本地训练与验证' }}</button>
    </div>
    <p class="scope">本地 LightGBM 训练用于回测和模型对照，不更改个人模拟盘的选股计划。</p>
    <p role="alert" v-if="error || job?.state==='failed'">{{ error || job?.message }}</p>
    <p v-if="!report">{{ result?'尚未训练，可用本机冻结样本进行验证。':'正在读取模型报告…' }}</p>
    <div v-if="report?.full" class="report-picker">
      <SelectField>
        <select v-model="view" aria-label="选择研究报告">
          <optgroup label="组合回测">
            <option v-if="result?.shortlist" value="shortlist">历史模型对比</option>
            <option v-if="report.full.account" value="account">账户周月收益</option>
            <option v-if="report.full.rotation" value="rotation">启动与轮动</option>
          </optgroup>
          <optgroup label="形态研究" v-if="result?.ema || (report.full.rotation && 'boards' in report.full.rotation)">
            <option v-if="result?.ema" value="ema">首次回踩</option>
            <option v-if="report.full.rotation && 'boards' in report.full.rotation" value="boards">连板检验</option>
          </optgroup>
          <optgroup label="强势回调">
            <option value="pool">全候选实验</option>
            <option value="original">原前三名实验</option>
          </optgroup>
        </select>
      </SelectField>
      <span v-if="view!=='ema' && view!=='shortlist'">训练于 {{ report.created.slice(0,19).replace('T',' ') }}</span>
    </div>
    <ModelShortlist v-if="view==='shortlist' && result?.shortlist" :report="result.shortlist"/>
    <WeeklyAccount v-else-if="report?.full?.account && view==='account'" :report="report.full.account" />
    <RotationStudy v-else-if="report?.full?.rotation && view==='rotation'" :report="report.full.rotation"/>
    <EmaStudy v-else-if="view==='ema' && result?.ema" :report="result.ema"/>
    <template v-else-if="view==='boards'">
      <BoardMonth v-if="report?.full?.rotation?.boards" :report="report.full.rotation.boards"/>
      <p v-else role="alert">本期连板检验不可用，请核查日线与训练日志。</p>
    </template>
    <FullModelReport v-else-if="report?.full && view!=='original'" :report="report.full" />
    <template v-else-if="report && model">
      <p>验证区间 {{ report.start }} 至 {{ report.end }}　本金 {{ report.capital.toLocaleString() }} 元　每次最多三分之一仓位，同时最多持有三只。</p>
      <div class="target">
        <strong>{{ !model.goals?'旧报告未核验周月目标':model.goals.passed?'完整周月均达标':'周月目标未全部达标' }}</strong>
        <span>平仓胜率 <b>{{ model.win===null?'暂无':model.win.toFixed(2)+'%' }}</b></span>
        <span>复合年化 <b>{{ percent(model.annual) }}</b></span>
        <span>最大回撤 <b>{{ percent(model.drawdown) }}</b></span>
        <span>周目标 ≥ 40% · 月目标 ≥ 30%</span>
      </div>
      <div class="actions">
        <div class="periods" role="group" aria-label="原前三名研究">
          <button v-for="name in originalTabs" :key="name" :aria-pressed="originalTab===name" @click="originalTab=name">{{ name }}</button>
        </div>
        <button :aria-pressed="!stress" @click="stress=false">标准费用</button>
        <button :aria-pressed="stress" @click="stress=true">压力费用</button>
      </div>
      <template v-if="originalTab==='组合对照'">
        <p>信号次日开盘尝试买入，再下一交易日收盘尝试卖出。买卖费用各为 {{ stress?'18、23':'8、13' }} 个基点。年化按每年 242 个交易日折算。</p>
        <DataList label="模型组合对照" :items="groups" :identify="g=>g.strategy"
          :fields="{策略:g=>g.strategy,平仓:g=>g.closed,胜率:g=>g.win,盈亏比:g=>g.payoff,累计收益:g=>g.total,年化收益:g=>g.annual,最大回撤:g=>g.drawdown,跳过:g=>g.skipped,未平仓:g=>g.remaining}">
          <template #胜率="{row}">{{ percent(row.win) }}</template>
          <template #盈亏比="{row}">{{ row.payoff?.toFixed(2)??'—' }}</template>
          <template #累计收益="{row}">{{ percent(row.total) }}</template>
          <template #年化收益="{row}">{{ percent(row.annual) }}</template>
          <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
        </DataList>
      </template>
      <template v-else-if="originalTab==='逐年验证'">
        <h3>逐年滚动验证</h3>
        <p>取冻结研究库每天原规则前三名中的 2～10 元样本。模型分至少 {{ report.threshold }} 分才入组。同名额组按当日模型入组数量取原排序。只用当年以前已退出的标签训练。平仓按退出年份计，末年仅到 {{ report.end }}。</p>
        <DataList label="逐年滚动验证" :items="folds" :identify="f=>f.year"
          :fields="{年份:f=>f.year,训练样本:f=>f.train,最后标签:f=>f.last_label,测试样本:f=>f.test,通过:f=>f.passed,平仓:f=>f.metrics?.closed,胜率:f=>f.metrics?.win,区间收益:f=>f.metrics?.total,最大回撤:f=>f.metrics?.drawdown}">
          <template #胜率="{row}">{{ percent(row.metrics?.win??null) }}</template>
          <template #区间收益="{row}">{{ percent(row.metrics?.total??null) }}</template>
          <template #最大回撤="{row}">{{ percent(row.metrics?.drawdown??null) }}</template>
        </DataList>
      </template>
      <template v-else-if="originalTab==='新增交易日' && report.recent">
        <h3>新增交易日验证 · {{ report.recent.start }} 至 {{ report.recent.end }}</h3>
        <p>{{ report.recent.days }} 个核验日，新增 {{ report.recent.samples }} 条候选，{{ report.recent.completed }} 条已取得完整标签。逐日使用此前已完成的交易训练。重新以 {{ report.capital.toLocaleString() }} 元起算，未平仓按市值计。零平仓不计算胜率，短区间只列实际收益。</p>
        <DataList label="新增交易日对照" :items="recentGroups" :identify="g=>g.strategy"
          :fields="{策略:g=>g.strategy,平仓:g=>g.closed,胜率:g=>g.win,盈亏比:g=>g.payoff,区间收益:g=>g.total,最大回撤:g=>g.drawdown,跳过:g=>g.skipped,未平仓:g=>g.remaining}">
          <template #胜率="{row}">{{ row.win===null?'暂无':percent(row.win) }}</template>
          <template #盈亏比="{row}">{{ row.payoff?.toFixed(2)??'—' }}</template>
          <template #区间收益="{row}">{{ percent(row.total) }}</template>
          <template #最大回撤="{row}">{{ percent(row.drawdown) }}</template>
        </DataList>
      </template>
      <template v-else>
        <h3>收盘研究评分 · {{ result?.day || '暂无可比记录' }}</h3>
        <p>模型最后标签须早于信号日。末期模型用 {{ report.train }} 个已退出样本训练，最后标签 {{ report.last_label }}。分数未经概率校准，SHAP 贡献表示对模型原始对数几率的影响。历史库只含原前三名，扩展样本未经验证。所有分数仅供对照，不参与推荐排序或自动买入。</p>
        <DataList label="收盘研究评分" :items="result?.observations??[]" :identify="r=>r.code"
          :fields="{原序:r=>r.rank,股票:r=>r.name,代码:r=>r.code,模型分:r=>r.score,主要影响:r=>r.factor,贡献:r=>r.contribution,范围:r=>r.extended?'扩展样本':'个人名单前三'}">
          <template #模型分="{row}">{{ row.score.toFixed(2) }}</template>
          <template #贡献="{row}">{{ row.contribution.toFixed(3) }}</template>
        </DataList>
        <p>训练于 {{ report.created.slice(0,19).replace('T',' ') }}　LightGBM {{ report.version }}　输入为{{ report.features.join('、') }}。历史窗口已看过，尚无独立未来验证。</p>
      </template>
    </template>
  </section>
</template>

<style scoped>
.scope { font-size:13px; color:var(--muted) }
.report-picker { background:var(--tint); padding:12px 18px; display:flex; gap:10px 16px; flex-wrap:wrap; align-items:center; font-size:13px; color:var(--muted) }
.report-picker .choice-field { width:190px }
.periods { margin-right:auto; flex-wrap:wrap }
.actions,.target { display:flex; flex-wrap:wrap; align-items:center; gap:12px; padding:16px 18px }
h2,.actions h3 { margin:0 auto 0 0 }
h3 { margin:18px; font-size:15px }
p { font-size:13px; line-height:1.8; padding:0 18px 14px; color:var(--muted) }
.target { background:var(--tint); gap:20px }
.target strong { color:var(--amber) }
.target span { color:var(--muted); font-size:13px }
.target b { color:var(--ink); font-size:18px }
button[aria-pressed=true] { background:var(--soft); color:var(--accent) }
</style>
