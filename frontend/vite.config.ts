import { defineConfig } from 'vite'
import process from 'node:process'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  plugins: [vue()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: {
    outDir: '../backend/static',
    emptyOutDir: true,
    // 画布渲染依赖随图表按需加载，选股列表不预取整套图表库。
    rollupOptions: {
      output: { manualChunks: { renderer: ['zrender'] } }
    }
  },
  server: {
    host: '127.0.0.1', port: 5173, strictPort: true,
    proxy: { '/api': { target: 'http://127.0.0.1:' + (process.env.APP_PORT || '8765'), changeOrigin: true } }
  }
})
