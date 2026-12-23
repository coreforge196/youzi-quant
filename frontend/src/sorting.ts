/** 排序始终在完整筛选结果上执行，空值置后，并列保留原次序。 */
import { computed, reactive, ref } from 'vue'

type Value = number | string | null | undefined
const collator = new Intl.Collator('zh-CN', { numeric: true })

export function useSorting<T>(source: () => readonly T[], fields: Record<string, (row: T) => Value>) {
  const key = ref('')
  const descending = ref(false)
  const labels = Object.keys(fields)

  function toggle(label: string) {
    if (label !== key.value) {
      key.value = label
      descending.value = false
    } else if (!descending.value) {
      descending.value = true
    } else {
      key.value = ''
      descending.value = false
    }
  }

  const order = computed(() => key.value ? key.value + (descending.value ? '-desc' : '-asc') : '')
  const sorted = computed(() => {
    const items = source()
    if (!key.value) return items
    const field = fields[key.value]
    const direction = descending.value ? -1 : 1
    return [...items].sort((a,b) => {
      const x = field(a)
      const y = field(b)
      if (x == null || x === '') return y == null || y === '' ? 0 : 1
      if (y == null || y === '') return -1
      return direction * (typeof x === 'number' && typeof y === 'number'
        ? x - y : collator.compare(String(x), String(y)))
    })
  })
  return { sorted, order, sort: reactive({ labels, key, descending, toggle }) }
}

export type SortControl = ReturnType<typeof useSorting>['sort']
