<script setup lang="ts">
/** 模型只选择复核项，原始数字和可追溯链接来自对应轮次。 */
import { ref } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import { api } from '@/market'
import type { Study, StudyBrief } from '@/study'
import DataList from '@/DataList.vue'
const props=defineProps<{report:Study}>()
const emit=defineEmits<{save:[value:StudyBrief]}>()
const generating=ref(false)
const aiError=ref('')
async function generate(){
  if(generating.value) return
  generating.value=true
  aiError.value=''
  try {
    const result=await api<StudyBrief>('study/'+props.report.id+'/briefing',true)
    emit('save',result)
  }catch(e){ aiError.value=String(e) }
  finally {generating.value=false}
}
</script>
<template>
  <div class="actions ai">
    <h2>本轮复盘</h2>
    <button v-if="!report.brief" class="primary" :disabled="generating" @click="generate">
      <Sparkles :size="16"/>{{ generating?'正在生成…':'生成 AI 复盘' }}
    </button>
  </div>
  <p v-if="aiError" role="alert" class="notice warn">{{ aiError }}</p>
  <p class="hint" v-if="!report.brief">本地统计随扫描保存。手动生成将向 OpenAI 发送市场汇总与相关公开标题，可能计费。账户和持仓不发送。</p>
  <template v-else>
    <p class="hint">{{ report.brief.model }} · {{ report.brief.requested }} 请求 · 模型选择核验重点，依据与检查条件来自本地。</p>
    <article v-for="point in report.brief.focus" :key="point.index">
      <b>{{ point.check }}</b>　{{ report.facts[point.index].text }}
      <p>{{ point.action }}</p>
      <a v-if="report.facts[point.index].link" :href="report.facts[point.index].link" target="_blank" rel="noopener noreferrer">{{ report.facts[point.index].title }} ↗</a>
    </article>
  </template>
  <p class="hint">{{ report.facts[0].text }} {{ report.facts[1].text }} 同一股票仅计首个失效原因。</p>
  <DataList label="失效归因" :items="report.failures" :identify="f=>f.reason" :reset="report.id" empty="本轮没有失效或缺报记录"
    :fields="{失效或暂停原因:f=>f.reason,股票数:f=>f.count}"/>
</template>
<style scoped>
.ai { margin:18px; gap:12px }
.ai button { margin-left:auto }
.hint { line-height:1.8; margin:12px 18px; color:var(--muted); font-size:13px }
article { background:var(--tint); margin:12px 18px; padding:14px; border-radius:8px }
article p { margin-top:5px; color:var(--nav) }
</style>
