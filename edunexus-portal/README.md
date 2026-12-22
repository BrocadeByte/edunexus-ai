# EduNexus 学习平台前端

基于 Vue 3 和 Vite 构建学生端，支持课程浏览、学习中心、订单管理及 AI 助手对话。后端模块与 Agent 的运行方式见[项目首页](../README.md)。

## 开发与构建

在本目录下安装依赖，检查[代理配置](src/config/proxy.js)中的网关地址，再启动开发服务器。

```powershell
npm ci
npm run dev
```

启动后打开 Vite 输出的地址。使用真实业务数据时，需要网关和对应的后端服务。构建生产版本可运行 `npm run build`。
