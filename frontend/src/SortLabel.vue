<script setup lang="ts">
/** 点击列名依次升序、降序、恢复原序。窄列使用上下三角标识方向。 */
import { computed } from 'vue'
import type { SortControl } from '@/sorting'

const props = defineProps<{ sort: SortControl, label: string }>()
const active = computed(() => props.sort.key === props.label)
const hint = computed(() => !active.value ? '升序排列' : props.sort.descending ? '恢复原序' : '降序排列')
</script>

<template>
  <button type="button" class="sort-label" :class="{active}" :data-hint="label+' · '+hint"
    :aria-label="label+'，'+hint" @click="sort.toggle(label)">
    {{ label }}
    <svg width="8" height="12" viewBox="0 0 8 12" fill="currentColor" aria-hidden="true">
      <path d="M0 5 4 1 8 5Z" :opacity="active && !sort.descending ? 1 : .42"/>
      <path d="M0 7 4 11 8 7Z" :opacity="active && sort.descending ? 1 : .42"/>
    </svg>
  </button>
</template>

<style scoped>
button.sort-label { display:inline-flex; align-items:center; vertical-align:middle; font:inherit;
  gap:3px; color:inherit; white-space:nowrap; padding:2px 0; border:0; border-radius:3px; background:none }
button.sort-label:hover,button.sort-label.active { color:var(--accent) }
</style>
