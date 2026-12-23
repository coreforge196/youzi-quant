<script setup lang="ts">
/** 空账户页和账户管理共用开户表单，本金以整数元提交。 */
import { computed } from 'vue'
import { Plus } from 'lucide-vue-next'

const props = defineProps<{
  /** 最新核验日，尚未采集时为空。 */
  day: string
  /** 选股页带入的证券代码。 */
  seed?: string
  busy: boolean
  error: string
}>()
const capital = defineModel<number | ''>({ required: true })
const emit = defineEmits<{ create: [capital: number] }>()
const valid = computed(() => typeof capital.value === 'number' &&
  Number.isInteger(capital.value) && capital.value >= 1 && capital.value <= 100000000)

function submit() {
  if (props.busy || !props.day || !valid.value || typeof capital.value !== 'number') return
  emit('create', capital.value)
}
</script>

<template>
  <div class="open-account">
    <p v-if="!day">暂无可用交易日，请先到<a href="#quotes?tab=data">日线数据</a>更新行情。</p>
    <template v-else>
      <p>按最新核验日 {{ day }} 初始化，自动买入默认关闭。</p>
      <p v-if="seed">仅带入股票代码 {{ seed }}，按盘中报价重新核验。</p>
      <form class="actions" novalidate @submit.prevent="submit">
        <label>初始资金（元）
          <input v-model.number="capital" type="number" inputmode="numeric" :disabled="busy"
            min="1" max="100000000" step="1" required :aria-invalid="!valid">
        </label>
        <button class="primary" :disabled="busy || !valid"><Plus :size="15"/>创建模拟账户</button>
      </form>
      <p v-if="!valid" role="alert">请输入 1 至 100,000,000 之间的整数。</p>
    </template>
    <p v-if="error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.open-account { display:grid; gap:12px; color:var(--muted); font-size:13px }
.open-account p { margin:0; line-height:1.7 }
form { align-items:end; flex-wrap:wrap; gap:10px; max-width:480px; margin:0 }
label { display:grid; flex:1 1 146px; min-width:0; gap:6px }
input {
  width:100%; min-width:0; height:40px; color:var(--ink); background:var(--panel);
  border:1px solid var(--border); border-radius:7px; padding:0 12px
}
.primary { height:40px }
[role=alert] { color:var(--red) }
</style>
