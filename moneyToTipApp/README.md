# 忙里偷题 · App（复习端）

> Small tips, big steps.

React 18 + TypeScript + Vite + PWA + Capacitor。消费 moneyToTip 服务端（FastAPI）的 `/api/v1`，
可独立开发、构建、部署，也可共用同一份代码构建安卓应用。

## 开发

```bash
npm install
npm run dev      # http://localhost:5173/app/（/api 代理到 127.0.0.1:8000）
```

前提：服务端已启动（`mtt serve`，见 moneyToTip 工程）。

## 生产

```bash
npm run build    # 产物 dist/，由服务端挂在 /app/，或任意静态托管
```

## 安卓 · 局域网测试

```bash
# 后端先执行：uv run mtt serve --host 0.0.0.0 --port 8000
cp .env.capacitor.example .env.capacitor
# 将 VITE_API_BASE 改为后端电脑的局域网地址
npm run build:cap       # tsc + Vite capacitor mode + cap sync android
cd android
./gradlew assembleDebug # 需要 JDK 21 与 Android SDK 37
```

也可以直接用 Android Studio 打开 `android/` 构建 APK。`capacitor` mode 使用相对资源路径，不注册 Service Worker；普通 PWA 构建行为不变。`.env.capacitor` 只保存本机后端地址且已被 Git 忽略，不要写入凭证。局域网明文 HTTP 仅用于测试，正式分发改用 HTTPS。

Android 系统返回键由 `@capacitor/app` 接管：弹层优先关闭，题库/复习/我的等页面返回“今日”，仅在“今日”或登录页执行系统最小化；浏览器端不注册原生监听。

APK 首次使用 `.env.capacitor` 中的默认服务器地址。安装后可在登录页点击“设置服务器地址”，或在“我的”→“连接”中修改；支持自动补全 HTTP 协议，设置持久保存在本机。切换服务器会清除旧服务器的 token、查询缓存与复习快照，然后要求重新登录，之后改地址无需重新编译 APK。

## 结构

- `src/api/` — API 客户端 + 契约类型（与 moneyToTip 服务端对齐）
- `src/features/` — 复习会话状态机与快照、多范围学习计划、未来负荷、题库批量确认、记忆洞察组件
- 题库与计划均支持多标签过滤；计划可按多个题库、分类（含后代）或标签（OR）创建
- `src/pages/` — 今日 / 专注复习 / 学习计划 / 题库 / 导入 / 记忆洞察 / 我的 / 登录 / 首次引导
- `src/components/` — QuestionCard / AnswerArea / FeedbackPanel / CategorySelect 等

管理端是独立工程 [moneyToTipConsole](../moneyToTipConsole)（`/console/`，账号密码登录）。

设计约束：5 层视觉层级、术语黑名单（新学/巩固中/已掌握）、打开即一道题、
判定零模型成本。
