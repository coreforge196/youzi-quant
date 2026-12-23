# YouziQuant 网页端

在本目录运行 npm ci 安装依赖。npm run dev 启动开发页面，默认地址为 http://127.0.0.1:5173/ 。请求 /api 时由 Vite 转发至本地 FastAPI。开发前启动 [后端接口](../backend/README.md)。

npm test 运行组件测试，npm run build 执行 TypeScript 检查并将生产页面生成到 ../backend/static。该目录只存构建产物。
