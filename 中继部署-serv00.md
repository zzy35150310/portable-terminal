# 中继部署到 serv00（账号审核通过后照这个做）

中继程序只有 `relay_server.py` 一个文件，纯 Python 标准库，FreeBSD 上直接跑。
serv00 的 SSH 主机一般是 `sN.serv00.com`（N 看审核邮件 / 面板），用户名 `zzy35150310`。

## 1. 先从本机传文件

```bash
scp ~/Desktop/便携内网穿透启动器/relay_server.py zzy35150310@sN.serv00.com:~/relay_server.py
```

## 2. 登录 serv00，拿端口，起进程

```bash
ssh zzy35150310@sN.serv00.com
mkdir -p ~/relay && mv ~/relay_server.py ~/relay/
devil port list                      # 看分配到的端口，挑一个 TCP 端口，下面用 PORT 代替
cd ~/relay
nohup python3 relay_server.py --port PORT > relay.log 2>&1 &
sleep 1; cat relay.log               # 看到「中继已启动 0.0.0.0:PORT ...」就成了
```

- 想加登记口令（防止陌生人乱登记）：`python3 relay_server.py --port PORT --token 你的口令`
  客户端那边就输 `/relay http://sN.serv00.com:PORT 你的口令`（口令存在 `配置.json` 的 `relay_token`，不进 git）。
- 端口以 `devil port list` 实际显示的为准；serv00 重开机后端口可能变，日志里会打出来。
- 进程跟着 SSH 会话走：用 `nohup ... &` 起，退出 SSH 后还在。serv00 可能会清理长期空闲进程，被清掉就重跑上面那条 `nohup`；想开机自启可以试 `crontab -e` 加一行 `@reboot cd $HOME/relay && python3 relay_server.py --port PORT >> relay.log 2>&1`（面板禁用 crontab 就不折腾，手动重启也行）。
- 别把 `relay_nodes.json`、`relay.log` 提交到 git（`relay_nodes.json` 已加进 `.gitignore`）。

## 3. 验证中继活着

本机（或任何电脑）执行：

```bash
curl http://sN.serv00.com:PORT/
# {"ok": true, "service": "portable-terminal-relay", ..., "nodes": 0, ...}
```

## 4. 每台电脑设置一次中继

打开 `启动.command` → 主菜单 3 搜索引擎 → 搜索框输入：

```
/relay http://sN.serv00.com:PORT
```

有口令就 `/relay http://sN.serv00.com:PORT 你的口令`；也可以在 主菜单 6 时区与设置 → 4 中继服务器 里填。
成功会显示「✓ 中继地址已保存」和「✓ 中继上 N 个节点，同步到 M 个」。

之后：

- 任意一台电脑 `/share`（或发布网站）打开穿透 → 自动登记，别的电脑不用再粘贴网址；
- 任意一台电脑搜关键词 → 自动拉到全网节点并汇总结果；
- 单独输 `/relay` 看中继状态和当前节点清单，`/relay off` 关掉中继。

## 5. 本地先试（没 serv00 也能验证）

```bash
cd ~/Desktop/便携内网穿透启动器
python3 relay_server.py --port 8766 --data /tmp/relay_nodes.json
# 另开终端：
curl -s http://127.0.0.1:8766/
curl -s -X POST http://127.0.0.1:8766/register -H 'Content-Type: application/json' \
     -d '{"code":"TEST01","url":"https://example.trycloudflare.com","name":"测试机"}'
curl -s http://127.0.0.1:8766/nodes
```

把 `配置.json` 里的 `relay_url` 改成 `http://127.0.0.1:8766`（或 `/relay http://127.0.0.1:8766`）就能走完整流程。

## 常见问题

| 现象 | 原因 / 处理 |
| --- | --- |
| 客户端显示「中继没连上（超时 / 连不上）」 | 中继进程没跑、端口不对、或 serv00 防火墙没放这个端口；先在浏览器开 `http://sN.serv00.com:PORT/` 确认 |
| 显示「这个地址不是中继服务器」 | 地址填成了别的网站（比如 serv00 的默认网页）；要填 `http://sN.serv00.com:PORT` |
| 显示「口令不对」 | 中继启动时带了 `--token`，客户端 `/relay 地址 口令` 要输一样 |
| 登记成功但搜不到那台 | 那台电脑的穿透断了（免费隧道重启网址会变）；等它重新 `/share` 自动更新地址，或 `/node test` 看哪台离线 |
| 节点表越来越大 | `GET /nodes` 默认只看 1 小时内更新过的；垃圾数据直接停中继、删 `relay_nodes.json` 里对应条目重启 |
