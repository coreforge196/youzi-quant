<script setup lang="ts">
/** 展示行业样本和当时已公开的原文，不推定个股受益。 */
import { computed } from 'vue'
import type { IndustryFilterState } from '@/industry'
import { percent } from '@/market'

const props=withDefaults(defineProps<{model:IndustryFilterState,code:string,showOrder?:boolean}>(),{showOrder:true})
const item=computed(()=>props.model.find(props.code))
const stats=computed(()=>item.value?.stats)
const time=(s:string)=>s.slice(0,16).replace('T',' ')
</script>

<template>
  <div v-if="item" class="industry-evidence">
    <b>{{ item.label }}</b>
    <span v-if="stats">　{{ stats.up }}/{{ stats.count }} 上涨 · 均涨幅 {{ percent(stats.mean) }} · {{ stats.count<5?'样本偏少':stats.strong?'行业强势':'未达强势' }}</span>
    <span v-else>　无涨跌样本</span>
    <small v-if="model.recommended && showOrder">排序依据　{{ ['原策略顺序','关联积极报道','行业强势','行业强势、关联积极报道'][model.priority(code)] }}</small>
    <small>{{ model.statsAt }}　行业分类 {{ model.data?.vintage }}</small>
    <details v-if="item.topics.length">
      <summary>关联题材 · {{ item.topics.map(t=>t.name+(t.risks?'（含风险）':'')).join('、') }}</summary>
      <div v-for="t in item.topics" :key="t.name">
        <strong>{{ t.name }}</strong>　{{ t.count }} 件，风险或澄清 {{ t.risks }} 件
        <a :href="t.article.link" target="_blank" rel="noopener noreferrer">{{ t.article.title }} ↗</a>
        <small>{{ t.article.source }} · {{ t.article.status }} · {{ t.article.tone }}　发布 {{ time(t.article.published) }}　首见 {{ time(t.article.first_seen) }}</small>
      </div>
      <small>截至 {{ time(model.data!.at) }}，优先列出风险报道。行业相关不代表公司直接受益。</small>
    </details>
    <small v-else>当时未匹配到已收录的题材新闻</small>
  </div>
  <small v-else-if="model.data">未找到当时的行业分类</small>
</template>

<style scoped>
.industry-evidence { font-size:13px; white-space:normal; line-height:1.8; padding:10px 16px; background:var(--tint) }
small, a { display:block; font-size:12px }
summary { color:var(--accent); cursor:pointer }
small { color:var(--muted) }
</style>
