# 便携终端系统 v2.0

**一个双击就能用的本地终端系统：私密双向聊天、密码聊天室、内置搜索引擎（支持多节点联网搜索）、一键发网站到公网。**

> 原名「便携内网穿透启动器」，现在是 v2.0。
> 全部用 Python 标准库写成，Mac 上双击 `启动.command` 就开，不需要安装任何依赖。

![电脑端](预览图/电脑端.png)

## 它能干什么

- **私密双向聊天**：两方各选时区 → 按时间生成 6 位校验码 → 双方互验 → 一对一聊天、传文件（文字实时，图片可预览）
- **密码聊天室**：多人公网聊天室，进入要输密码
- **内置搜索引擎**：搜本机的内置应用、自己导入的网站、自带的成品库
- **多节点联网搜索**：每台电脑自动分配 6 位节点编码；一台电脑 `/share` 开共享变成搜索节点，别的电脑粘 `编码@网址` 就能远程搜它；可以同时挂多个节点，搜索时汇总结果，连不上的节点自动跳过
- **手机版网页搜索**：主菜单 7（或手机打 `公网网址/_search-app`）打开手机搜索页，一个搜索框搜本机 + 已添加节点 + 中继，结果标出来源节点；页面还显示本机节点编码、分享链接和中继状态
- **手机快速导入网站**：手机搜索页里选一个 `.zip` 或 `.html` 上传，自动解压到「我的网站/<名字>/」并生成应用信息，马上能搜到、能点开（最大 50MB）
- **成品库小游戏**：霓虹 2048、霓虹打砖块、霓虹扫雷、霓虹记忆翻牌、霓虹井字棋（手机和电脑都能玩，内置在成品库里可搜索）
- **时钟系统**：选时区、显示正常时间，给校验码和搜索时间用
- **发布网站**：把「我的网站」里的项目一键发到公网（cloudflared / localhost.run 两条免费通道，自动切换）
- **导入网站**：导入前端 / 后端文件夹

## 快速开始

```bash
git clone https://github.com/zzy35150310/portable-terminal.git
cd portable-terminal
open 启动.command          # Mac：或者双击它
```

**Windows**：装 Python 3（python.org 安装时勾上 *Add python.exe to PATH*），然后双击 `启动.bat`，或在文件夹里打开 cmd / PowerShell：

```bat
启动.bat
:: 或者
py -3 主程序.py
```

`启动.bat` 会自动 `chcp 65001`（UTF-8）并依次找 `py -3` / `python`。Windows 上没有 termios，方向键菜单用 `msvcrt` 读键；剪贴板用系统自带的 `clip`（不行再用 PowerShell `Set-Clipboard`）；私密聊天输入用 `msvcrt.kbhit()/getwch()` 轮询；云电脑穿透用 cloudflared Windows 版或自带的 ssh（localhost.run）。`relay_server.py` 本来就是纯标准库，Windows 上 `python relay_server.py --port 8766` 一样能跑。

### 直接装安装包（不用敲命令）

三个安装包都在 GitHub Release（`v1.0`：<https://github.com/zzy35150310/portable-terminal/releases/tag/v1.0>）和桌面。Release 附件名用英文：`portable-terminal-v1.0.apk`、`portable-terminal-v1.0.dmg`、`portable-terminal.exe`，下载后分别对应桌面上的 `便携终端-v1.0.apk`、`便携终端系统-v1.0.dmg`、`便携终端系统-v1.0.exe`。

| 平台 | 安装包 | 怎么用 |
| --- | --- | --- |
| Android 8.0+ | `便携终端-v1.0.apk`（约 25 KB，debug 签名，包名 `com.portable.terminal`） | 安装后打开「便携终端」→ 在电脑主菜单 7「手机搜索页」复制网址，填进最上面的输入框 → 点「打开」。只填 `IP:端口` 或域名会自动补 `http://` 并打开 `/_search-app`；填完整 URL 按原样打开。地址存在 SharedPreferences，下次启动自动打开；返回键先在网页里后退，退到头再退出 App；网页里的文件上传走系统文件选择器（SAF，不用存储权限），手机搜索页的「选择文件 → 上传并导入」能直接用。 |
| macOS | `便携终端系统-v1.0.dmg` | 打开后把「便携终端系统」拖进 Applications（或直接双击）→ Terminal 里弹出主菜单。App 启动器会先把程序和资源拷到 `~/Library/Application Support/PortableTerminal`，所以从只读 DMG 直接运行也能保存配置、聊天记录和导入的网站；升级版本时只刷新内置目录，不覆盖「我的网站」。 |
| Windows 10/11 64 位 | `便携终端系统-v1.0.exe`（约 9.4 MB，PyInstaller onefile） | 双击就能跑，不用装 Python。第一次运行会在 exe 旁边放出 `应用/ 资源库/ 我的网站/ 预览图/` 和说明文档，`配置.json`、`聊天数据` 也在 exe 旁边生成。 |

手机连不上时先确认：电脑端「手机搜索页」还开着、地址没抄错、手机和电脑网络互通（公网隧道用 `https://xxxx.trycloudflare.com/_search-app`；模拟器访问宿主机用 `10.0.2.2:端口`）。

第一次会让你选时区（输入编号回车），然后进主菜单：

```
1  私密双向聊天   两方选时区 · 时间校验码互验 · 一对一聊天/传文件
2  密码聊天室     多人公网聊天室
3  搜索引擎       找本机软件 + 多节点远程搜 / 开共享节点
4  发布网站       把「我的网站」里的项目发到公网
5  导入网站       导入前端/后端文件夹
6  时区与设置     切时区 / 改昵称 / 改密码
7  手机搜索页     手机浏览器搜本机 + 多节点（走公网隧道）
0  退出
```

公网网址来自免费通道：先试 `cloudflared`，不通会自动切 `localhost.run`；两个都没连上就在本机用 `http://127.0.0.1:端口` 访问。

## 私密双向聊天怎么用

![双向校验](预览图/双向校验.png)

1. **主人**：主菜单选 1 → 输昵称 → 终端给出「私密链接」和 6 位主人校验码（每 5 分钟换一组，旧的还能再用 5 分钟），把链接发给对方
2. **访客**：打开链接 → 选自己的时区（20 个可选）→ 输入主人校验码 + 昵称 → 页面给出访客校验码
3. **主人**：终端会提醒「对方已通过你的校验」，把访客校验码输进终端 → 互验完成，进入一对一聊天

![手机端](预览图/手机端.png)

聊天里：直接打字回车发送；`/file 路径` 发文件；`/who` 看双方时间；`/help` 帮助；`/quit` 结束。

## 时区选择

![选时区](预览图/选时区.png)

## 多节点联网搜索怎么用

主菜单 3 进入搜索引擎，搜索框里除了直接搜关键词，还能用这些命令：

| 命令 | 作用 |
| --- | --- |
| `/share` | 把本机开成搜索节点：打开内网穿透，显示 `节点编码` 和 `编码@网址` 分享串（自动复制到剪贴板） |
| `/node add 编码@网址` | 添加/更新一个节点（只贴网址也行，会自动认出编码和昵称；同编码覆盖旧网址） |
| `/node del 编码` | 删除节点（也可用清单编号） |
| `/node test` | 并发测试所有节点通不通，显示在线索引数和延迟 |
| `/nodes` | 节点管理面板：列表 / 添加 / 删除 / 测试 |
| `/relay 中继地址 [口令]` | 设置多节点中继服务器（serv00）；之后打开穿透自动登记，搜关键词自动拉全网节点。`/relay` 单独输看状态，`/relay off` 关掉 |
| `关键词` | 本机 + 所有已添加节点一起搜，结果汇总按相关度排序，标出 `[节点 编码 · 来源]` |
| `@编码 关键词` | 只搜那一个节点，例如 `@QURMRQ 时钟` |

步骤：

1. **A 电脑**：搜索引擎里输 `/share` → 得到 `QURMRQ@https://xxxx.lhr.life`
2. **B 电脑**：搜索引擎里输 `/node add QURMRQ@https://xxxx.lhr.life`
3. **B 电脑**：直接输 `时钟` → 本机结果和 A 电脑上的软件结果一起显示在原终端窗口里（不开新窗口）

说明：

- 每台电脑第一次启动自动生成 6 位节点编码，存在 `配置.json` 的 `node_code`；节点清单存在 `search_nodes`
- 节点接口是只读的：`GET /_search` 返回节点信息，`GET /_search?q=关键词` 返回搜索结果（只有名称、简介、标签等，不含本机路径）
- 多个节点并发查询，连不上 / 超时（每个最多 3 秒）/ 返回不对的节点直接跳过并在结果页标出，不拖住其它节点
- 免费隧道每次重开网址会变：节点重新 `/share` 后，把新分享串在对方 `/node add` 一次即可（编码不变，自动覆盖）
- 远程结果可输编号看只读详情；在本机启动/发布请用本机索引里的同名软件
- 私密聊天、密码聊天室、发布网站、导入网站等原有功能保持不变

### 中继服务器：不用互相粘贴网址（自动登记 + 自动发现）

不用中继时，每台电脑要把 `/share` 给的「编码@网址」手工发到另一台电脑 `/node add`。
在公网机器（例如 serv00）上跑 `relay_server.py` 当**中继**后，这台机器就是「通讯录」：

1. 每台电脑只需设置一次中继地址：搜索引擎输入 `/relay http://你的中继地址:端口`（有口令就 `/relay 地址 口令`；设置页第 4 项也能填），存在 `配置.json` 的 `relay_url` / `relay_token`
2. 这台电脑一打开内网穿透（`/share` 或发布网站），隧道一通就自动 `POST /register` 把「节点编码 + 穿透网址 + 昵称」登记到中继。编码是主键：隧道重开网址变了，再登记一次就是更新地址
3. 别的电脑打开搜索引擎输关键词时，会先从 `GET /nodes` 拉全网节点（合并进本地 `search_nodes`，标 `from: relay`，自己 / 手填的节点优先不被覆盖），再并发去搜；本机、手填节点、中继发现的所有节点结果汇总显示在原来的终端窗口里
4. 极端情况：本机连不上各节点网址但能连中继时，自动改让中继 `GET /search?q=关键词` 代为并发查询汇总

中继接口（都返回 JSON，`service` 字段为 `portable-terminal-relay`）：

| 方法 路径 | 作用 |
| --- | --- |
| `GET /` | 服务信息 + 节点数 |
| `GET /nodes?max_age=秒` | 节点清单，默认只看 3600 秒内更新过的（`max_age=0` 全部） |
| `GET /search?q=关键词` | 中继代为并发查各节点并汇总（每个节点最多等 4 秒，坏的跳过） |
| `POST /register` | 登记 / 更新节点：`{"code":"可选","url":"https://...","name":"昵称"}`，没带 code 就给同一个网址沿用旧编码，否则分配新 6 位编码 |
| `POST /unregister` | 下线：`{"code":"..."}` 或 `{"url":"..."}` |

节点表存在同目录的 `relay_nodes.json`（`--data` 可改），重启后还在；`--token 口令`（或环境变量 `RELAY_TOKEN`）设了以后登记要带 `X-Relay-Token`，读清单不收口令。只用标准库。

**部署到 serv00（FreeBSD）**：账号审核通过后按 [中继部署-serv00.md](中继部署-serv00.md) 做，命令一共 5 行。本机也可以先起一个试：

```bash
python3 relay_server.py --port 8766 --data /tmp/relay_nodes.json
# 另开一个终端（或另一台电脑）设置中继：
#   搜索引擎输入 /relay http://127.0.0.1:8766
```

### 手机版网页搜索（手机浏览器打开）

手机也能搜，不用开电脑终端：

1. 电脑主菜单选 `7 手机搜索页` → 自动开本地服务 + 内网穿透，终端打印并复制公网网址（`https://xxxx.trycloudflare.com/_search-app`）
2. 手机浏览器打开这个网址（或电脑终端里任意穿透网址 + `/_search-app`；密码聊天室首页底部也有「🔎 用手机搜索」入口）
3. 输入关键词 → 页面请求 `/_search-app/api/search?q=关键词`，后端把**本机索引 + 已添加节点 + 中继发现/代查**的结果汇总排序，每条标出「本机」或「节点 编码」
4. 页面下面能看到**本机节点编码**、**分享链接**（`编码@网址`，可一键复制）和中继状态——把分享链接发给别人就能连这台电脑
5. 没配中继、没添加节点也都行，只搜本机；某个节点连不上自动跳过，不拖住其它结果
6. **快速导入网站**：页面上的「📦 快速导入网站」卡片，选手机里的 `.zip` 或 `.html` 文件上传即可（最大 50MB）。服务器会校验路径穿越 / 压缩炸弹 / 只收 zip 和 html，重名自动加 `-2` 后缀，导入完立刻能在搜索里搜到并显示「▶ 打开」链接
7. 成品库里的游戏也能在结果里直接点「▶ 打开」，不用先导入

接口（只读，JSON）：

| 方法 路径 | 作用 |
| --- | --- |
| `GET /_search-app` | 手机搜索页（单文件 HTML/CSS/JS，无外部 CDN，深色适配手机屏） |
| `GET /_search-app/api/info` | 节点编码、分享链接、中继地址/状态、节点数 |
| `GET /_search-app/api/search?q=关键词` | 本机 + 节点 + 中继汇总搜索（成品库/我的网站结果带 `open` 链接） |
| `POST /_search-app/api/import` | 手机上传导入网站：支持 multipart 的 `file` 字段，或原始 zip/html 加 `?filename=`；成功返回名字、文件和 `/_site/<名字>/` 打开链接 |
| `GET /_site/<名字>/` `GET /_lib/<名字>/` | 只读预览「我的网站」/「成品库」里的某个站点 |

手机页写死在本机 `应用/手机搜索/index.html`，通过同一个隧道端口提供；私密聊天 `/_pv`、密码聊天室 `/_chat` 和老的 `/_search` 节点接口都保持原样。中继地址仍在电脑终端用 `/relay` 改（页面只显示）。

### 安装包怎么从源码构建

**Android APK**（需要 JDK 17 + Android SDK；`android-app/local.properties` 写 `sdk.dir=/path/to/Android/sdk`，它不进 git）：

```bash
cd android-app
./gradlew testDebugUnitTest assembleDebug
# 产物：android-app/app/build/outputs/apk/debug/app-debug.apk
# 拷到桌面改名：便携终端-v1.0.apk
```

**Mac DMG**（不需要额外安装工具，用 macOS 自带的 `hdiutil` / `iconutil` / `sips` + Python 3）：

```bash
packaging/mac/build-dmg.sh 1.0        # 生成 ~/Desktop/便携终端系统-v1.0.dmg
```

脚本会：用 `packaging/mac/make_icon.py` 画蓝色终端图标（`AppIcon.icns`）；把全部 `.py`、`应用/ 资源库/ 我的网站/ 预览图/` 和说明文档放进 `便携终端系统.app/Contents/Resources`（不放个人 `配置.json` 和 `聊天数据`）；`Contents/MacOS/portable-terminal`（来自 `packaging/mac/launcher.sh`）先把程序同步到 `~/Library/Application Support/PortableTerminal`，再用 Terminal 打开 `启动.command`；做 ad-hoc 签名并用 `hdiutil` 压成 DMG（里面带 `Applications` 快捷方式和 `安装说明.txt`）。

**Windows EXE**：`.github/workflows/build-windows.yml` 在 `windows-latest` 上装 PyInstaller 后执行：

```bat
pyinstaller --onefile --name portable-terminal ^
  --add-data "应用;应用" --add-data "资源库;资源库" --add-data "我的网站;我的网站" --add-data "预览图;预览图" ^
  --add-data "README.md;." --add-data "使用说明.txt;." 主程序.py
```

触发方式：GitHub Actions 里手动 `Run workflow`，或推送 `v*` 标签（标签构建会顺带把 `portable-terminal.exe` 传进对应的 GitHub Release）。`主程序.py`、`服务器.py`、`搜索引擎.py` 已处理 `sys.frozen`：exe 所在目录作为可写根目录，首次运行从 PyInstaller 的临时目录复制内置资源过去。没有 Windows 机器时也可以从 Actions 的 Artifacts 下载 `portable-terminal.exe`。

### 自动化测试

```bash
python3 -m unittest discover -s tests -v
cd android-app && ./gradlew testDebugUnitTest      # Android 地址整理单测（9 条）
```

覆盖：节点编码生成与持久化、分享串解析、`/_search` 接口（不泄露路径）、节点添加/删除、多节点并发汇总与坏节点跳过、渲染输出、起第二个真实服务进程模拟「另一台电脑」的端到端搜索；以及中继：登记/编码沿用/网址变更/过期过滤/口令/中继代查、客户端登记 + 拉清单 + 手动节点不被覆盖 + 中继挂了报错 + 全部节点连不上时回退中继代查；Windows：`msvcrt` 键码解码（方向键/回车/Esc/Ctrl+C）、`_read_key` 走 msvcrt 分支、聊天字符轮询、`clip`+PowerShell 剪贴板回退、`启动.bat` 内容、`relay_server.py --port` 启动、拦掉 `termios/tty` 导入后主程序仍能导入并读键；Android：`UrlTools.normalizeUrl` / `isLoadable` 的 9 条 JVM 单测，另在 Android 11 模拟器（`kl_test`）实际装包验证了首页、填 `10.0.2.2:8899` 自动补 `/_search-app`、JS 搜索、重启自动打开上次地址、文件选择器选中文件回传网页、返回键网页后退。

## 目录结构

```
主程序.py        主菜单和交互（搜索引擎多节点命令、/share、跨平台按键）
服务器.py        HTTP 服务、房间、Token、隧道、/_search 节点接口、跨平台剪贴板
私密.py          私密房间、校验码
时钟.py          时区与时钟
搜索引擎.py      内置搜索（search_scored 带分数）
节点.py          多节点联网搜索：节点编码、节点清单、远程并发查询、中继登记/拉清单
relay_server.py  中继服务端（部署在 serv00 等公网机器，单文件纯标准库）
中继部署-serv00.md  中继部署步骤
tests/           自动化测试（标准库 unittest）
启动.command     macOS 双击启动
启动.bat         Windows 双击启动（CRLF、chcp 65001、找 py/python）
android-app/     Android 壳 App（Java + WebView，包名 com.portable.terminal，versionName 1.0，含 9 条 JVM 单测）
packaging/mac/   Mac 打包脚本：build-dmg.sh / launcher.sh / make_icon.py / Info.plist
.github/workflows/build-windows.yml   GitHub Actions 构建 Windows EXE（PyInstaller onefile）+ 标签自动传 Release
资源库/          内置成品：便签墙、番茄时钟、世界时钟、记账本、极简待办，以及霓虹小游戏（2048 / 打砖块 / 扫雷 / 记忆翻牌 / 井字棋 / 贪吃虫）
应用/            密码聊天室、私密聊天、手机搜索
预览图/          截图
```

## 说明

- 支持 macOS（双击 `启动.command` / 安装 DMG）、Windows 10/11（双击 `启动.bat` 或运行 EXE）、Android 8.0+（APK）；Linux 可手动 `python3 主程序.py`
- 源码运行需要 Python 3.8+（macOS 自带；Windows 从 python.org 安装并勾选 Add to PATH）；直接装安装包不需要另外装 Python
- APK 用 debug 签名，自用安装够用；DMG 用 ad-hoc 签名（本机自用，首次打开如被拦，右键 → 打开）
- 发到公网用的是免费隧道，网址每次启动会变，退出时自动关闭

## License

MIT
