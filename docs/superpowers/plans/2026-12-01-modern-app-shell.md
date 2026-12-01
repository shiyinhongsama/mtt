# 学习端现代视觉升级与 Capacitor 局域网交付计划

**Goal:** 在不重写学习逻辑的前提下，让学习端形成统一、现代的移动体验，并可用 Capacitor 构建连接局域网后端的安卓包。

**Architecture:** 沿用 React + CSS Modules + 设计令牌；Capacitor 仅提供原生容器。普通构建保持 PWA 行为，`capacitor` mode 使用相对资源路径、空 PWA 注册模块和显式 API 地址。

**Tech Stack:** React 18、TypeScript、Vite 5、vite-plugin-pwa、Capacitor 9、Vitest、Playwright。

## 约束

- 设计依据：`docs/superpowers/specs/2026-12-01-modern-app-shell-design.md`。
- 不改学习语义、API 类型和复习状态机；失败与加载状态保持可见。
- 360px 无横向溢出，触控目标 ≥44px，动效尊重 reduced motion。
- `.env.capacitor` 为机器本地配置，不提交；示例文件不含凭证。
- 只有实际执行并通过的检查才能勾选。

### Task 1: 统一设计基础与应用壳

- [x] 更新色彩、字体、间距、圆角、阴影、焦点和 reduced-motion 令牌。
- [x] 更新顶栏、图标底部导航、全局表单/按钮与旧页面兼容样式。
- [x] 运行 AppShell、Button 与相关组件测试。

### Task 2: 升级核心学习路径

- [x] 今日页：层次化欢迎区、渐变进度卡、计划卡、7 天负载与洞察入口。
- [x] 复习页：题干卡、选项、填空、反馈、自评按钮与专注顶栏。
- [x] 题库页：搜索筛选、列表卡片、状态标签和分页。
- [x] 登录与我的页面共享新视觉，不改变文案所承载的操作语义。

### Task 3: 完成 Capacitor 局域网构建链路

- [x] API 客户端支持 `VITE_API_BASE`，默认相对路径不变。
- [x] 增加 Capacitor 构建模式、PWA noop、安卓平台与明文 HTTP 配置。
- [x] 本地环境变量改为示例 + 本地忽略，补齐安卓构建产物忽略规则。
- [x] 文档记录后端 `--host 0.0.0.0`、重新同步和 APK 构建步骤。

### Task 4: 验证与交付

- [x] `npm test` 通过。
- [x] `npm run build`（PWA）与 `npm run build:cap` 通过。
- [x] 真实浏览器验收今日、复习、题库、洞察三视口并更新视觉基线。
- [x] 更新 README 的实际交付状态，检查 `git status` 无意外产物。
- [x] 使用 JDK 21 + Android SDK 37 完成 Debug APK 编译，验证包信息与 V2 调试签名。
- [ ] APK 真机安装与局域网学习流程验收（当前无已连接安卓设备，不得声称通过）。

### Task 5: APK 运行时服务器地址

- [x] API 客户端支持本机持久化地址，构建默认值仅作为首次使用默认值。
- [x] 登录页与“我的”页提供原生服务器设置弹层，校验并规范化 HTTP / HTTPS 地址。
- [x] 切换服务器清理旧 token、TanStack Query 缓存和复习快照，保留设备服务器设置。
- [x] 地址、弹层与页面切换测试通过；PWA、Capacitor 和 Debug APK 重新构建通过。
