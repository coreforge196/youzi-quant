<script setup lang="ts">
/** 独立查看完整历史快照中的股票，允许查询未入选标的和退市前行情。 */
import { onMounted, ref } from 'vue'
import MarketChart from '@/MarketChart.vue'
import { api } from '@/market'

interface Coverage {
  full: boolean
  downloaded: number
  first?: string
  last?: string
  stocks?: number
  bars?: number
}
const info = ref<Coverage>()
const error = ref('')
const code = ref('')
const day = ref('')
const active = ref<{code: string, day: string}>()

async function refresh() {
  try {
    info.value = await api<Coverage>('coverage')
    day.value = info.value.last ?? ''
    error.value = ''
  } catch {
    error.value = '无法读取完整日线库，请核对文件和校验结果。'
  }
}

onMounted(refresh)
</script>

<template>
  <section class="panel">
    <h2>沪深历史日线</h2>
    <p v-if="error">{{ error }}</p>
    <p v-else-if="!info">正在核对行情范围…</p>
    <template v-else-if="info.full">
      <p>{{ info.first }} 至 {{ info.last }}，覆盖 {{ info.stocks?.toLocaleString() }} 只证券、{{ info.bars?.toLocaleString() }} 条日线。未复权，图表只显示截止日及以前有成交的记录。</p>
      <form class="actions" @submit.prevent="active={code,day}">
        <input v-model.trim="code" placeholder="六位股票代码" aria-label="股票代码" required pattern="[0-9]{6}" maxlength="6">
        <input v-model="day" type="date" aria-label="截止日" required :min="info.first" :max="info.last">
        <button class="primary">查询日线</button>
      </form>
      <template v-if="active">
        <h2>{{ active.code }} · 截至 {{ active.day }}</h2>
        <MarketChart batch="archive" :day="active.day" :code="active.code" />
      </template>
    </template>
    <div v-else>
      <p>请按 README 安装历史日线库。已下载 {{ (info.downloaded / 1e6).toFixed(1) }} MB，完整性校验通过后可查阅。</p>
      <button @click="refresh">刷新状态</button>
    </div>
  </section>
</template>

<style scoped>
form { display: flex; flex-wrap: wrap; margin-bottom: 22px }
input { flex: none; width: 156px; padding: 9px; border: 1px solid var(--border); border-radius: 6px }
input:focus { outline: 2px solid var(--blue) }
</style>
