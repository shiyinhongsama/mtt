import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.mtt.app",
  appName: "忙里偷题",
  webDir: "dist",
  // 局域网测试后端是 http://192.168.x.x，必须允许明文 HTTP
  server: {
    cleartext: true,
  },
  android: {
    allowMixedContent: true,
  },
};

export default config;
