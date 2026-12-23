<script setup lang="ts">
/** 本机研究本金和选股范围。页面输入元，接口传递整数分。 */
import { ref } from 'vue'
import { Save, Wallet } from 'lucide-vue-next'
import { api, type PricePlan } from '@/market'

/** 个人设置不进入公开报告或研究基线。 */
const props = defineProps<{ plan?: PricePlan | null, running: boolean }>()
const emit = defineEmits<{ saved: [plan: PricePlan], notify: [message: string, failed: boolean] }>()
const minimum = ref((props.plan?.min_fen ?? 100) / 100)
const maximum = ref((props.plan?.max_fen ?? 1500) / 100)
const capital = ref<number | undefined>(props.plan?.capital)
const saving = ref(false)

async function save() {
  if (!capital.value || minimum.value > maximum.value) {
    emit('notify', '请核对本金和价格上下限', true)
    return
  }
  saving.value = true
  try {
    const plan = await api<PricePlan>('price-plan', {
      capital: capital.value,
      min_fen: Math.round(minimum.value * 100),
      max_fen: Math.round(maximum.value * 100)
    })
    emit('saved', plan)
    emit('notify', '个人选股范围已保存', false)
  } catch (error) {
    emit('notify', String(error), true)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section>
    <h2><Wallet :size="19"/>个人选股范围</h2>
    <form @submit.prevent="save">
      <label>研究本金（元）<input type="number" required min="1" max="1000000000" v-model.number="capital"></label>
      <label>最低收盘价（元）<input type="number" min="0.01" max="100000" step="0.01" required v-model.number="minimum"></label>
      <label>最高收盘价（元）<input type="number" min="0.01" max="100000" step="0.01" required v-model.number="maximum"></label>
      <p>{{ plan ? '价格含上下限，适用于强势回调、条件选股和回调记录。逆势补位固定筛选 1～10 元，已有模拟账户的资金不会改变。' : '未设置时，强势回调沿用原始范围。逆势补位固定筛选 1～10 元。' }}</p>
      <div class="actions"><button class="primary" :disabled="saving || running"><Save :size="16"/>保存范围</button></div>
    </form>
  </section>
</template>

<style scoped>
section { padding:22px 24px }
h2 { margin-bottom:16px }
label { display:flex; align-items:center; justify-content:space-between; gap:10px; min-height:48px }
input { width:116px; padding:7px 10px; border:1px solid var(--border); border-radius:6px }
p { color:var(--muted); font-size:13px; line-height:1.75; margin:10px 0 16px }
@media(max-width:650px) { section { padding:18px 16px } }
</style>
