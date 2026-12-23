// @vitest-environment jsdom
/** 合成信号只验证界面筛选和行情跳转。 */
import { mount } from '@vue/test-utils'
import { test,expect } from 'vitest'
import GoldenWatch from '@/GoldenWatch.vue'

test('默认流通盘限制，量能与临近条件独立，筛选不会更改原始信号',async()=>{
  const base={code:'600001',name:'测试一',price:6,change:.02,ratio:1.5,turn:3,cap:80,amount:3,near:false,
    volume:true,medium:true,fresh:true,phase:'当日金叉'}
  const rows=[base,{...base,code:'600002',medium:false,cap:400},
    {...base,code:'600003',volume:false,near:true,phase:'临近金叉，未确认'}]
  const page=mount(GoldenWatch,{props:{day:'2026-12-21',rows}})
  const checks=page.findAll('input[type="checkbox"]')
  expect(page.findAll('tbody tr')).toHaveLength(2)
  expect(page.text()).not.toContain('600002')
  await checks[1].setValue(true)
  expect(page.findAll('tbody tr')).toHaveLength(1)
  expect(page.get('a').attributes('href')).toBe('#quotes?code=600001&day=2026-12-21')
  await checks[3].setValue(true)
  expect(page.text()).toContain('没有匹配')
  await checks[1].setValue(false)
  expect(page.get('tbody tr').text()).toContain('600003')
  await page.setProps({rows:[...rows,{...base,code:'600004',earlier:true}]})
  expect(page.text()).not.toContain('600004')
  await page.get('.filters button').trigger('click')
  expect(page.text()).toContain('600004')
  expect(page.text()).not.toContain('600003')
  expect(rows).toHaveLength(3)
  page.unmount()
})
