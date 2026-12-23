<script setup lang="ts">
/** 同一套行业和题材筛选用于收盘、分时、盘中和条件选股。 */
import SelectField from '@/SelectField.vue'
import type { IndustryFilterState } from '@/industry'

withDefaults(defineProps<{model:IndustryFilterState, allowRanking?:boolean, intraday?:boolean, reviewing?:boolean}>(),{allowRanking:true})
</script>

<template>
  <div class="industry-filter">
    <div v-if="allowRanking!==false" class="ranking">
      <button type="button" :aria-pressed="model.recommended" @click="model.recommended=true">{{ reviewing?'可回看名单':'研究观察' }}</button>
      <button type="button" :aria-pressed="!model.recommended" @click="model.recommended=false">{{ intraday?'完整名单':'原策略顺序' }}</button>
    </div>
    <template v-if="model.data?.vintage || model.active">
    <SelectField>
      <select aria-label="行业筛选" v-model="model.sector">
        <option value="">全部行业</option>
        <option v-for="s in model.options" :key="s.key" :value="s.key">{{ s.label }}</option>
      </select>
    </SelectField>
    <SelectField>
      <select aria-label="题材筛选" v-model="model.topic">
        <option value="">全部题材</option>
        <option v-for="name in model.choices" :key="name" :value="name">{{ name }}</option>
      </select>
    </SelectField>
    <label><input type="checkbox" v-model="model.strong"> 只看强势行业</label>
    <button v-if="model.active" @click="model.reset">重置</button>
    <span v-if="model.active">行业与题材匹配 {{ model.count }} / {{ model.total }}</span>
    <details>
      <summary>{{ model.statsAt }} · 行业覆盖 {{ model.covered }} / {{ model.total }}</summary>
      <p>观察排序先看行业强势，再看是否有明确积极报道且没有关联风险提示，同档沿用策略顺序。分类快照 {{ model.data?.vintage }}。强势行业要求至少 5 只有效样本、上涨占比至少 60%、平均涨幅为正。题材取信号前七日已收录的新闻，按行业关键词关联，包含风险报道。仅筛选当前名单，不改变原排名或模拟自动买入。</p>
    </details>
    </template>
  </div>
  <p v-if="model.error" role="alert">{{ model.error }}</p>
  <p v-else-if="model.data && !model.data.vintage">缺少当时的行业分类，保留原名单。</p>
</template>

<style scoped>
.industry-filter { display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding:12px 16px; background:var(--panel); border-bottom:1px solid var(--border); font-size:13px }
summary, button { color:var(--accent); cursor:pointer }
details, p, span { color:var(--muted); line-height:1.7 }
details[open] { width:100% }
label { cursor:pointer }
.ranking { display:flex; gap:3px; padding:3px; border-radius:7px; background:var(--tint); border:1px solid var(--border) }
.ranking button { padding:5px 9px; color:var(--nav); border-radius:5px }
.ranking button[aria-pressed=true] { background:var(--soft); color:var(--accent); font-weight:600 }
</style>
