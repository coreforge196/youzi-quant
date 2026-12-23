// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import JobLog from '@/JobLog.vue'
import type { Status } from '@/market'

const jobs: Status['jobs'] = Array.from({ length: 14 }, (_, i) => ({
  id: 14 - i, started: '2026-12-16 19:00:00', kind: 'increment',
  message: i ? '记录' + i : '沪深日线采集 · 2026-11-06 未复权日线',
  state: i === 0 ? 'running' : i === 12 ? 'failed' : 'success',
}))
const status: Status = { latest: null, jobs }

afterEach(() => vi.unstubAllGlobals())

test('进度只在日志里解释，状态轮询保持页码，筛选可命中下一页的失败任务', async () => {
  const view = mount(JobLog, { props: { status } })
  expect(view.findAll('tbody tr')).toHaveLength(10)
  expect(view.text()).toContain('正在采集 2026-11-06 的未复权日线')
  await view.get('[aria-label="下一页"]').trigger('click')
  await view.setProps({ status: { ...status, jobs: [...jobs] } })
  expect(view.findAll('tbody tr')).toHaveLength(4)
  await view.get('[aria-label="任务状态"]').setValue('failed')
  expect(view.get('tbody').text()).toContain('记录12')
  expect(view.get('input').element.value).toBe('1')
  await view.get('[aria-label="任务名称"]').setValue('verify')
  expect(view.text()).toContain('没有符合条件的任务')
})

test('日志超出状态摘要时按页查询，更新进度不重复请求，筛选走服务端', async () => {
  const fetch = vi.fn(async (path: string) => path.includes('state=failed')
    ? Response.json({ total: 1, rows: [jobs[12]] })
    : Response.json({ total: 45, rows: jobs.slice(0, 10) }))
  vi.stubGlobal('fetch', fetch)
  const view = mount(JobLog, { props: { status: { ...status, has_more_jobs: true } } })
  await flushPromises()
  expect(view.text()).toContain('共 45 条')
  await view.setProps({ status: { ...status, has_more_jobs: true, jobs: [{ ...jobs[0], message: '已更新进度' }] } })
  expect(view.get('tbody').text()).toContain('已更新进度')
  expect(fetch).toHaveBeenCalledTimes(1)
  await view.get('[aria-label="下一页"]').trigger('click')
  await flushPromises()
  expect(fetch.mock.calls[1][0]).toBe('/api/v1/jobs?page=2&size=10')
  await view.get('[aria-label="任务状态"]').setValue('failed')
  await flushPromises()
  expect(fetch.mock.calls[2][0]).toBe('/api/v1/jobs?page=1&size=10&state=failed')
  expect(view.findAll('tbody tr')).toHaveLength(1)
})
