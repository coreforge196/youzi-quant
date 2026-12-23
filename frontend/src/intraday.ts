/** 行情只作屏幕对照，切换批次或离开选股页会停止轮询并丢弃旧响应。 */
import { computed, ref, watch } from 'vue'
import { api } from '@/market'

interface Tick {
  time: string
  price: number
  change: number
  peak: number
  surged: boolean
}

interface Snapshot {
  day: string
  state: 'closed' | 'gap' | 'ready' | 'unavailable'
  threshold: number
  rows: Record<string, Tick>
}

export function useIntraday(batch: () => string | undefined) {
  const snapshot = ref<Snapshot>()
  const failed = ref(false)
  const showToday = ref(true)
  const hideSurged = ref(true)
  const live = computed(() => showToday.value && snapshot.value?.state === 'ready')
  const ticks = computed(() => snapshot.value?.rows ?? {})
  const count = computed(() => Object.values(ticks.value).filter(t => t.surged).length)
  const latestTime = computed(() => Object.values(ticks.value).map(t => t.time).sort().at(-1))
  const refreshKey = ref(0)
  function refreshQuotes() {
    refreshKey.value++
  }
  watch([batch, refreshKey], ([id], [previous], cleanup) => {
    let stale = false
    let timer: number
    cleanup(() => {
      stale = true
      clearTimeout(timer)
    })
    if (id !== previous) {
      snapshot.value = undefined
      failed.value = false
      showToday.value = true
    }
    if (!id) return
    async function update() {
      try {
        const result = await api<Snapshot>('records/'+id+'/intraday')
        if (stale) return
        snapshot.value = result
        failed.value = false
      } catch {
        if (stale) return
        failed.value = true
        snapshot.value = undefined
      }
      timer = window.setTimeout(update, 30000)
    }
    void update()
  }, { immediate:true })
  return { snapshot, failed, showToday, hideSurged, live, ticks, count, latestTime, refreshQuotes }
}
