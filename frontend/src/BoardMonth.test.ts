// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import BoardMonth from '@/BoardMonth.vue'

test('触及翻倍、净翻倍和大额亏损都按已退出事件计算，账户独立',async()=>{
  const report={start:'2020-01-02',end:'2026-10-15',horizon:20,account_start:'2024-01-02',
    groups:[{level:3,signals:20,pending:1,missing:1,blocked:8,closed:10,delayed:1,touched:2,doubled:1,
      lost20:3,win:40,mean:-1,worst:-50,account:{closed:4,remaining:1,total:-5,annual:-3,win:25,drawdown:-7,balance:38000}}]}
  const view=mount(BoardMonth,{props:{report}})
  const events=view.get('[aria-label="连板单笔事件"]').text()
  expect(events).toContain('2 笔（20.00%）')
  expect(events).toContain('1 笔（10.00%）')
  expect(events).toContain('3 笔（30.00%）')
  expect(view.find('[aria-label="连板账户回放"]').exists()).toBe(false)
  await view.get('[aria-label="连板检验范围"] button:nth-child(2)').trigger('click')
  expect(view.find('[aria-label="连板单笔事件"]').exists()).toBe(false)
  expect(view.get('[aria-label="连板账户回放"]').text()).toContain('38000.00')
  view.unmount()
})
