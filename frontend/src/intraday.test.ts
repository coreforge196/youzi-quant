// @vitest-environment jsdom
import { effectScope, nextTick, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import { useIntraday } from '@/intraday'

afterEach(() => vi.unstubAllGlobals())

test('仅显示当前批次快照，切换历史后丢弃延迟响应', async () => {
  const selected = ref<string | undefined>('a')
  const scope = effectScope()
  let resolve!: (response: Response) => void
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({
    state:'ready', rows:{'600001':{time:'10:30:00',surged:true}, '600002':{time:'10:30:01',surged:false}}
  })).mockImplementation(() => new Promise<Response>(done => {resolve=done}))
  vi.stubGlobal('fetch',fetch)
  const watch = scope.run(() => useIntraday(() => selected.value))!
  await flushPromises()
  expect(watch.live.value).toBe(true)
  expect(watch.latestTime.value).toBe('10:30:01')
  expect(watch.hideSurged.value).toBe(true)
  expect(watch.count.value).toBe(1)
  watch.refreshQuotes()
  await nextTick()
  selected.value = undefined
  await nextTick()
  resolve(Response.json({state:'ready',rows:{}}))
  await flushPromises()
  expect(watch.live.value).toBe(false)
  expect(watch.snapshot.value).toBeUndefined()
  scope.stop()
})
