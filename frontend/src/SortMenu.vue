<script setup lang="ts">
 import SelectField from '@/SelectField.vue'
/** 移动端将隐藏表头的排序入口移到筛选区。 */
import type { SortControl } from '@/sorting'
defineProps<{ sort: SortControl }>()
</script>

<template>
  <SelectField class="sort-menu">
    <select aria-label="列表排序" :value="sort.key"
      @change="sort.toggle(($event.target as HTMLSelectElement).value)">
      <option value="">默认顺序</option>
      <option v-for="key in sort.labels" :key="key">{{ key }}</option>
    </select>
  </SelectField>
  <button v-if="sort.key" class="sort-menu" @click="sort.descending=!sort.descending">{{ sort.descending ? '降序' : '升序' }}</button>
</template>

<style scoped>
@media(min-width:761px) { .sort-menu { display:none } }
</style>
