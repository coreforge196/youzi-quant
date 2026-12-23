<script setup lang="ts">
/** 桌面固定侧栏，窄屏使用模态导航抽屉。 */
import { Moon, Sun, X } from 'lucide-vue-next'
import { mainPages, menuOf, pages, type Page } from '@/navigation'

/** 当前路由、移动菜单状态及已生效的计划。 */
defineProps<{ page: Page, running?: boolean, dark: boolean, open: boolean }>()
defineEmits<{ close: [], theme: [] }>()
</script>

<template>
  <div v-if="open" class="shade" @click="$emit('close')"></div>
  <aside id="sidebar" :class="{ open }">
    <div class="brand">
      <svg width="34" height="34" viewBox="0 0 36 36" aria-hidden="true">
        <path d="M3 15V29Q3 32 6 32H10V19Z M14 11V32H21V4Z M25 9V32H29Q32 32 32 29V2Z" fill="currentColor"/>
        <path d="M2 4H10L14 11V17Z" fill="currentColor" opacity=".55"/>
      </svg>
      <span>YouziQuant</span>
      <button class="mobile" aria-label="关闭菜单" @click="$emit('close')"><X :size="19"/></button>
    </div>
    <nav aria-label="主导航">
      <a v-for="key in mainPages" :key="key" :href="'#'+key" @click="$emit('close')"
        :aria-current="key===menuOf(page) ? 'page' : undefined">
        <component :is="pages[key].icon" :size="18" :stroke-width="1.8"/>{{ pages[key].title }}
        <span v-if="key==='tasks' && running" class="running" role="status" aria-label="有任务运行中" data-hint="有任务运行中"/>
      </a>
    </nav>
    <div class="side-base">
      <button @click="$emit('theme')">
        <component :is="dark ? Sun : Moon" :size="17"/>{{ dark ? '浅色模式' : '深色模式' }}
      </button>
    </div>
  </aside>
</template>

<style scoped>
aside { position:fixed; inset:0 auto 0 0; z-index:10; width:var(--side);
  background:var(--panel); color:var(--ink); border-right:1px solid var(--border);
  display:flex; flex-direction:column; overflow:auto }
.brand, a, button { display:flex; align-items:center; gap:12px }
.brand { height:64px; flex:none; border-bottom:1px solid var(--border);
  font:700 19px/1 "Segoe UI",sans-serif; letter-spacing:-.5px; padding:0 17px; gap:10px }
.brand svg { color:var(--accent); padding:4px; border-radius:8px; background:var(--panel); box-shadow:0 2px 10px #2563eb29 }
.running { width:7px; height:7px; border-radius:50%; margin-left:auto; background:var(--ma5) }
nav { padding:14px 10px }
a, button { height:44px; width:100%; padding:0 15px; border-radius:7px; color:var(--nav);
  font-size:15px; font-weight:500; text-decoration:none; margin-bottom:5px }
a:hover, button:hover { background:var(--tint); color:var(--accent) }
a:hover, a:focus, a:active, a[aria-current] { text-decoration:none }
[aria-current], [aria-current]:hover { background:var(--soft); color:var(--accent); font-weight:650 }
.side-base { margin-top:auto; padding:12px 10px; border-top:1px solid var(--border) }
.side-base button { justify-content:flex-start }
.side-base span { color:var(--accent); margin-left:auto; font-size:13px }
.mobile,.shade { display:none }
@media(max-width:960px) {
  aside { width:225px; transform:translateX(-100%); visibility:hidden; transition:transform .2s ease,visibility .2s }
  aside.open { transform:none; visibility:visible }
  .shade { display:block; position:fixed; inset:0; z-index:9; background:#090f2966 }
  .mobile { display:flex; margin:0 0 0 auto; width:28px; padding:0 }
}
</style>
