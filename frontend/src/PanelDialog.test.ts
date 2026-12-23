// @vitest-environment jsdom
/** 弹窗内的列表需要和表单处在同一交互层。 */
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import { h } from 'vue'
import PanelDialog from '@/PanelDialog.vue'
import SelectField from '@/SelectField.vue'

test('弹窗内容点击不会误关，提交中不能取消，正常支持遮罩和 Esc', async () => {
  const view = mount(PanelDialog, { props:{ title:'管理', busy:true }, slots:{ default:'表单' } })
  await view.get('.dialog-content').trigger('click')
  await view.get('dialog').trigger('cancel')
  await view.get('dialog').trigger('click')
  expect(view.emitted('close')).toBeUndefined()
  await view.setProps({busy:false})
  await view.get('.dialog-content').trigger('click')
  expect(view.emitted('close')).toBeUndefined()
  await view.get('dialog').trigger('cancel')
  await view.get('dialog').trigger('click')
  expect(view.emitted('close')).toHaveLength(2)
  view.unmount()
})

test('下拉层在弹窗内可见，先收起列表再退出弹窗', async () => {
  const view = mount(PanelDialog, { attachTo:document.body, props:{title:'设置'},
    slots:{default:()=>h(SelectField, {}, {
      default:()=>h('select', {}, [h('option', '方案一'), h('option', '方案二')])
    })} })
  const trigger = view.get('[role="combobox"]')
  await trigger.trigger('click')
  expect(view.get('dialog [role="listbox"]').text()).toContain('方案二')
  await trigger.trigger('keydown', { key:'Escape' })
  expect(view.find('[role="listbox"]').exists()).toBe(false)
  expect(view.emitted('close')).toBeUndefined()
  view.unmount()
})
