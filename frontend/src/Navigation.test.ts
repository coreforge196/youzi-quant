// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import Sidebar from '@/Sidebar.vue'
import Notifications from '@/Notifications.vue'
import { currentPage, pages, mainPages, menuOf } from '@/navigation'

test('个人模拟盘与研究账户的旧链接保持隔离，兼容工具与记录', () => {
  expect(currentPage('#paper?account=4&tab=orders')).toBe('paper')
  expect(currentPage('#paper?model=shape')).toBe('models')
  expect(currentPage('#models')).toBe('models')
  expect(currentPage('#paper?model')).toBe('models')
  expect(menuOf('models')).toBe('study')
  expect(currentPage('#screener')).toBe('screener')
  expect(currentPage('#screener?strategy=close')).toBe('tools')
  expect(currentPage('#filters')).toBe('tools')
  expect(menuOf('tools')).toBe('screener')
  expect(menuOf('picks')).toBe('screener')
  expect(currentPage('#strength')).toBe('strength')
  expect(currentPage('#tools?strategy=strength')).toBe('strength')
  expect(currentPage('#screener?strategy=strength')).toBe('strength')
  expect(menuOf('strength')).toBe('screener')
  expect(menuOf('researchTasks')).toBe('tasks')
})

afterEach(() => {
  location.hash = ''
  vi.useRealTimers()
})

test('七个主菜单保留子页路径，非法地址回到策略选股', async () => {
  const view = mount(Sidebar, { props: { page: 'quotes', open: true, dark: false } })
  expect(view.get('[aria-current=page]').text()).toBe('个股行情')
  expect(view.findAll('nav a')).toHaveLength(7)
  expect(view.get('a[href="#tasks"]').text()).toBe('计划任务')
  expect(view.get('a[href="#events"]').text()).toBe('题材追踪')
  expect(view.find('nav h3').exists()).toBe(false)
  expect(view.findAll('nav a').map(link => link.text())).toEqual(mainPages.map(key => pages[key].title))
  expect(view.find('.running').exists()).toBe(false)
  await view.setProps({ running: true, page:'logs' })
  expect(view.get('[aria-current=page]').text()).toBe('计划任务')
  expect(menuOf('review')).toBe('study')
  expect(menuOf('records')).toBe('screener')
  expect(view.get('a[href="#tasks"] .running').attributes('aria-label')).toBe('有任务运行中')
  for (const item of view.findAll('nav a')) {
    location.hash = item.attributes('href') ?? ''
    expect(item.text()).toBe(pages[currentPage()].title)
  }
  location.hash = '#constructor'
  expect(currentPage()).toBe('screener')
  await view.get('.side-base button').trigger('click')
  expect(view.emitted('theme')).toHaveLength(1)
  await view.get('.shade').trigger('click')
  expect(view.emitted('close')).toHaveLength(1)
})

test('右侧通知允许手动关闭，自动消失并限制显示数量', async () => {
  vi.useFakeTimers()
  const view = mount(Notifications)
  view.vm.show('提交中', 'info')
  view.vm.show('选股完成')
  view.vm.show('网络错误', 'error')
  view.vm.show('已保存')
  await view.vm.$nextTick()
  expect(view.findAll('.toast')).toHaveLength(3)
  expect(view.text()).not.toContain('提交中')
  await view.get('[aria-label="关闭通知"]').trigger('click')
  expect(view.text()).not.toContain('选股完成')
  await vi.advanceTimersByTimeAsync(4100)
  expect(view.text()).toBe('网络错误')
  await vi.advanceTimersByTimeAsync(3500)
  expect(view.findAll('.toast')).toHaveLength(0)
  view.unmount()
})
