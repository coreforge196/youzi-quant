// @vitest-environment jsdom
import { expect, test, vi } from 'vitest'
import { DOMWrapper, mount } from '@vue/test-utils'
import DateField from '@/DateField.vue'

test('日历限制在可用交易日，可跨月选择，点击输入框拦截系统日历', async () => {
  const view = mount(DateField, {
    props: { modelValue:'2026-12-16', min:'2026-11-30', max:'2026-12-16', days:['2026-11-30','2026-12-16'] }
  })
  const calendar = document.querySelector('dialog.calendar') as HTMLDialogElement
  const panel = new DOMWrapper(calendar)
  calendar.showModal = vi.fn()
  calendar.close = vi.fn()
  const click = new MouseEvent('click', {cancelable:true})
  view.get('input').element.dispatchEvent(click)
  await view.vm.$nextTick()
  expect(click.defaultPrevented).toBe(true)
  expect(calendar.showModal).toHaveBeenCalledOnce()
  expect(panel.get('[aria-label="2026-12-15"]').attributes('disabled')).toBeDefined()
  expect(panel.get('[aria-label="下个月"]').attributes('disabled')).toBeDefined()
  await panel.get('[aria-label="上个月"]').trigger('click')
  expect(panel.get('[aria-label="上个月"]').attributes('disabled')).toBeDefined()
  await panel.get('[aria-label="2026-11-30"]').trigger('click')
  expect(view.emitted('update:modelValue')).toEqual([['2026-11-30']])
  expect(calendar.close).toHaveBeenCalledOnce()
  view.unmount()
})
