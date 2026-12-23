<script setup lang="ts">
/** 只读逆势补位首次保存的结果，成交记录以个人模拟账户为准。 */
import { ref, watch } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import DataList from '@/DataList.vue'
import { api, type Status } from '@/market'

interface SignalRow {
  day: string
  created: string
  strategy?: string
  code: string | null
  name: string | null
  price: number | null
  reason: string
}

const props = defineProps<{ status: Status }>()
const rows = ref<SignalRow[]>([])
const loading = ref(true)
const failed = ref(false)
const reload = ref(0)
const fields = {
  信号日: (row: SignalRow) => row.day,
  选股模型: (row: SignalRow) => row.strategy ?? '历史版本',
  入选股票: (row: SignalRow) => row.name || row.code,
  收盘价: (row: SignalRow) => row.price,
  选股依据: (row: SignalRow) => row.reason,
}
watch([reload, () => props.status.jobs.find(job => job.kind === 'increment' && job.state === 'success')?.id],
  async (_next, _prior, cleanup) => {
    let cancelled = false
    cleanup(() => { cancelled = true })
    loading.value = true
    failed.value = false
    try {
      const data = await api<SignalRow[]>('flow/history')
      if (!cancelled) rows.value = data
    } catch {
      if (!cancelled) failed.value = true
    } finally {
      if (!cancelled) loading.value = false
    }
  }, { immediate: true })
</script>

<template>
  <section class="flow-history">
    <div class="list-filters actions">
      <h2>策略选股记录</h2>
      <span>成交情况见<a href="#paper">模拟盘</a></span>
      <button :disabled="loading" @click="reload++"><RefreshCw :size="15"/>刷新</button>
    </div>
    <p v-if="failed" role="alert" class="notice warn">无法读取记录，请刷新重试。</p>
    <p v-else-if="loading" role="status" class="empty">正在读取选股记录…</p>
    <DataList v-else mobile-sort label="策略选股记录" :items="rows" :identify="row => row.day" :fields="fields"
      empty="暂无选股记录。首次核验收盘信号后，结果会保存到这里。">
      <template #信号日="{row}"><time :datetime="row.day">{{ row.day }}</time></template>
      <template #入选股票="{row}">
        <a v-if="row.code" :href="'#quotes?code='+row.code+'&day='+row.day">{{ row.name }} {{ row.code }}</a>
        <span v-else>无入选</span>
      </template>
      <template #收盘价="{row}">{{ row.price == null ? '—' : row.price.toFixed(2)+' 元' }}</template>
    </DataList>
  </section>
</template>

<style scoped>
.list-filters { padding:16px 20px; flex-wrap:wrap }
.list-filters span, td span { font-size:13px; color:var(--muted) }
.list-filters button { margin-left:auto }
.flow-history :deep(td:last-child) { min-width:210px; white-space:normal; line-height:1.7 }
@media(max-width:540px) {
  .list-filters { padding:12px }
  .list-filters span { order:3; width:100% }
}
</style>
