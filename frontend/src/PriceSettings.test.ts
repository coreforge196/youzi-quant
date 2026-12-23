// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import PriceSettings from '@/PriceSettings.vue'
import PriceCost from '@/PriceCost.vue'

const plan = { min_fen:100, max_fen:1500, capital:50000 }
afterEach(() => vi.unstubAllGlobals())

test('输入元按整数分保存，不提交倒置价格', async () => {
  const request = vi.fn().mockResolvedValue(Response.json(plan))
  vi.stubGlobal('fetch', request)
  const view = mount(PriceSettings, { props: { running:false, plan } })
  await view.findAll('input')[1].setValue('16')
  await view.get('form').trigger('submit')
  expect(request).not.toHaveBeenCalled()
  await view.findAll('input')[1].setValue('1')
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(JSON.parse(request.mock.calls[0][1].body)).toEqual(plan)
  expect(view.emitted('saved')?.[0][0]).toEqual(plan)
})

test('100 股按信号收盘价估算，不加交易费用', () => {
  const view = mount(PriceCost, { props:{plan,price:8.51} })
  expect(view.text()).toContain('851 元')
  expect(view.text()).toContain('1.70%')
})
