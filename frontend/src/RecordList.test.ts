// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import RecordList from '@/RecordList.vue'
import type { Selection } from '@/market'

test('跨信号日分页，查看走势保留批次和股票，日期和搜索按全量筛选', async () => {
  const record: Selection = {
    id: 'a', date: '2026-12-16', stamp: '', valid: 10, total: 10, issues: {},
    picks: Array.from({ length: 10 }, (_, i) => ({
      code: '00000' + i, name:'测试' + i, sector:'', rank:i + 1, price:8, r:0,
      prev:8, r5:0, avg:0, amount:0, count:1, dates:''
    }))
  }
  const older = { ...record, id:'b', date:'2026-12-15', picks:[record.picks[0]] }
  const view = mount(RecordList, { props: { records: [record, older] } })
  await view.get('[aria-label="下一页"]').trigger('click')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  await view.get('td button').trigger('click')
  expect(view.emitted('select')).toEqual([['b', '000000']])
  await view.get('[aria-label="搜索选股记录"]').setValue('测试0')
  expect(view.findAll('tbody tr')).toHaveLength(2)
  await view.get('[aria-label="信号日期"]').setValue(older.date)
  expect(view.findAll('tbody tr')).toHaveLength(1)
  expect(view.get('tbody').text()).toContain(older.date)
  expect(view.get('tbody').text()).toContain('———')
})
