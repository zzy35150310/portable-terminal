# 便携终端 Android App（v1.0）

一个极简的 WebView 壳：打开后在上面填电脑的「手机搜索页」地址，下面直接显示搜索页。

- 应用名：**便携终端**；包名 `com.portable.terminal`；`versionName 1.0`（debug 签名，自用安装）
- 只用 Android 框架 API，没有第三方依赖；Java 17，`minSdk 26`（Android 8.0+），`targetSdk 34`
- 首页地址输入框 + 「打开」按钮 + WebView；地址存 `SharedPreferences`（`portable_terminal/last_url`），下次启动自动打开
- 地址整理（`UrlTools.normalizeUrl`）：
  - 只填域名 / `IP:端口` → 自动补 `http://` 并打开 `/_search-app`
  - 填了完整路径的 URL → 原样打开
  - 粘贴了带说明文字的一整行 → 自动截出 `http://` / `https://` 开头的部分
- 允许明文 HTTP（`usesCleartextTraffic` + `network_security_config`）；只申请 `INTERNET` / `ACCESS_NETWORK_STATE`
- 返回键：WebView 能后退就先在网页里后退，退到头再退出 App
- 文件上传：`WebChromeClient.onShowFileChooser` → 系统文件选择器（`ACTION_GET_CONTENT`，SAF，不用存储权限），支持多选，选完通过 `onActivityResult` 回传给网页；手机搜索页的「选择文件 → 上传并导入」可直接用
- 网页出错时顶部显示橙色提示；页面里的链接留在 WebView 内；屏幕旋转不重建 Activity（`configChanges`）
- 图标：自适应图标（蓝底白色终端窗口 `>_`，矢量绘制）

## 构建

需要 JDK 17、Android SDK（`compileSdk 34`、`build-tools`）。在 `android-app/local.properties` 写：

```properties
sdk.dir=/Users/你的用户名/Library/Android/sdk
```

然后：

```bash
export JAVA_HOME=/opt/homebrew/opt/openjdk@17
export ANDROID_HOME="$HOME/Library/Android/sdk"
./gradlew testDebugUnitTest assembleDebug
# 产物：app/build/outputs/apk/debug/app-debug.apk
cp app/build/outputs/apk/debug/app-debug.apk ~/Desktop/便携终端-v1.0.apk
```

`gradle.properties` 里默认给 Gradle 配了 `127.0.0.1:7890` 代理（下载 Android Gradle Plugin 用），没有代理时可以删掉那四行 `systemProp.*`。

## 测试

`app/src/test/java/com/portable/terminal/UrlToolsTest.java` 有 9 条 JVM 单测：

```bash
./gradlew testDebugUnitTest
```

模拟器手工验收（已做，Android 11 / API 30，AVD `kl_test`）：

1. 安装后打开：首页显示地址框、「打开」按钮和四步说明
2. 本机起 `服务器.LocalServer`（端口 8899），模拟器里填 `10.0.2.2:8899` → 自动变成 `http://10.0.2.2:8899/_search-app` 并加载出「手机搜索」页
3. 页面里输入关键词点「搜索」→ 返回「本机 0 个 · 共 0 个结果」和空结果提示，JS `fetch` 正常
4. 杀掉 App 重开 → 自动填回上次地址并加载，键盘不自动弹出
5. 点「选择文件（zip / html）」→ 打开系统文件选择器 → 选 `apk-test.html` → 回到页面显示「已选: apk-test.html (0.00 MB)」，「上传并导入」按钮变亮
6. 点页面底部「← 回到主页」→ 按返回键 → 回到搜索页（App 没有退出）
