// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import SystemSettings from '@/SystemSettings.vue'
import TaskSchedule from '@/TaskSchedule.vue'
import type { Schedule } from '@/market'

const schedule: Schedule = { enabled: true, run_time: '18:30', retry_minutes: 60 }
const props = { schedule, hasReport: false, running: false }

function mockRequests() {
  const request = vi.fn()
  vi.stubGlobal('fetch', request)
  return request
}

afterEach(() => vi.unstubAllGlobals())

test('打开计划表单无需注册或额外请求，修改时间后显式提交', async () => {
  const request = mockRequests()
  const view = mount(TaskSchedule, { props })
  await flushPromises()
  expect(request).not.toHaveBeenCalled()
  expect(view.text()).not.toContain('Windows')
  expect(view.text()).toContain('等待首次检查')
  await view.setProps({ lastCheck: '2026-12-16 18:31:00' })
  expect(view.get('time').text()).toBe('2026-12-16 18:31:00')
  expect(view.find('a').exists()).toBe(false)
  await view.find('select').setValue('19:15')
  await view.setProps({ schedule: { ...schedule } })
  expect(view.find('select').element.value).toBe('19:15')
  const updated = { ...schedule, run_time: '19:15' }
  request.mockResolvedValueOnce(Response.json(updated))
  await view.find('form').trigger('submit')
  await flushPromises()
  expect(request).toHaveBeenLastCalledWith('/api/v1/settings', {
    method: 'PUT', headers: { 'X-Lab': 'local', 'Content-Type': 'application/json' },
    body: JSON.stringify(updated)
  })
  expect(view.emitted('saved')).toEqual([[updated]])
  expect(view.text()).toContain('设置已保存')
  expect(view.emitted('notify')).toEqual([['设置已保存', false]])
})

test('系统设置不再展示计划，维护按钮按忙碌状态禁用', async () => {
  mockRequests().mockResolvedValue(Response.json({state:'verified',size:1001402368,expected:1001402368}))
  const view = mount(SystemSettings, { props: { running:false, hash:'#settings?tab=reports', hasReport:true } })
  await flushPromises()
  const button = (name: string) => view.findAll('button').find(b => b.text() === name)!
  expect(view.get('.reports a').attributes('href')).toBe('/api/v1/report')
  expect(view.text()).not.toContain('复核基线')
  await view.setProps({hash:'#settings?tab=data'})
  await flushPromises()
  expect(view.find('.reports').exists()).toBe(false)
  expect(view.text()).not.toContain('上次自动检查')
  expect(view.text()).not.toContain('注册任务')
  for (const name of ['离线验证', '复核基线', '重新校验']) await button(name).trigger('click')
  expect(view.text()).toContain('SHA-256 校验通过')
  expect(view.emitted('submit')).toEqual([['verify'], ['baseline'], ['history']])
  expect(view.get('a[href="#quotes?tab=data"]').text()).toContain('增量更新')
  await view.setProps({ running: true })
  expect(button('复核基线').element.disabled).toBe(true)
})

test.each([['missing','下载历史库'],['partial','继续下载'],['corrupt','重试下载'],['invalid','重新校验']])(
  '历史库状态 %s 对应维护操作 %s', async (state, action) => {
    const request = mockRequests().mockResolvedValue(Response.json({state,size:200,expected:1000}))
    const view = mount(SystemSettings,{props:{running:false,hasReport:false,hash:'#settings?tab=data'}})
    await flushPromises()
    expect(request.mock.calls[0][0]).toBe('/api/v1/history/status')
    expect(view.text()).toContain(action)
    expect(view.text()).not.toContain('校验通过')
    expect(view.emitted('submit')).toBeUndefined()
    view.unmount()
  }
)

test.each([
  ['missing', '下载历史库', '约 1.00 GB'],
  ['partial', '继续下载', '还需下载约 800.0 MB'],
  ['corrupt', '重试下载', '重新下载整库']
])('历史库 %s 先说明下载流量，确认后才提交', async (state, action, message) => {
  const request = mockRequests().mockResolvedValue(Response.json({ state, size: 2e8, expected: 1e9 }))
  const view = mount(SystemSettings, { props: { running: false, hasReport: false, hash: '#settings?tab=data' } })
  await flushPromises()
  const button = view.findAll('.row button').find(b => b.text() === action)!
  await button.trigger('click')
  expect(view.get('dialog').text()).toContain(message)
  await view.get('dialog .cancel').trigger('click')
  await flushPromises()
  expect(view.emitted('submit')).toBeUndefined()
  await button.trigger('click')
  await view.get('dialog .approve').trigger('click')
  await flushPromises()
  expect(view.emitted('submit')).toEqual([['history']])
  expect(request).toHaveBeenCalledTimes(1)
  view.unmount()
})

test('确认历史库下载期间其他任务启动，不提交过期操作', async () => {
  mockRequests().mockImplementation(async () => Response.json({ state: 'missing', size: 0, expected: 1e9 }))
  const view = mount(SystemSettings, { props: { running: false, hasReport: false, hash: '#settings?tab=data' } })
  await flushPromises()
  await view.findAll('.row button').find(b => b.text() === '下载历史库')!.trigger('click')
  await view.setProps({ running: true })
  await view.get('dialog .approve').trigger('click')
  await flushPromises()
  expect(view.emitted('submit')).toBeUndefined()
  expect(view.emitted('notify')).toEqual([['任务或历史库状态已变化，请核对后重试。', true]])
  view.unmount()
})

test('保存失败保留本次修改，不能误报成功', async () => {
  const request = mockRequests()
  const view = mount(TaskSchedule, { props })
  await flushPromises()
  request.mockResolvedValueOnce(Response.json({ detail: '已有任务' }, { status: 409 }))
  await view.get('input').setValue(false)
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(view.text()).toContain('已有任务')
  expect(view.emitted('saved')).toBeUndefined()
  expect(view.emitted('notify')?.[0][1]).toBe(true)
  expect(view.get('select').element.disabled).toBe(true)
})
