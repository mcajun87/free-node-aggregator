# free-node-aggregator

只给主页地址，自动翻分页、进文章、按日期模板展开，合并成一个固定订阅地址。

## 抓取逻辑

1. 并发打开 sources.txt 里的每个页面源，收集三类链接：文章页、分页页、订阅文件；`.txt` 记入待抓、`.yaml` 单独记入 clash_links.txt（不占抓取预算）
2. 每个站点先翻 2 页分页（浅翻），拿到足够多的文章列表
3. 每个站点抽最新 3 篇文章，从里面认订阅链接，并识别**日期模板**：`.../2026/12/0-20261202.txt`、`.../2026/12/05-xxx.txt`、`.../mlfenx-20261205.txt` 这类按天命名、且索引位 `0-5` 固定的地址
4. 模板用"昨天"的地址探活，通了就按 `SYNC_DAYS`（默认 90 天）展开成全部日期，一天 6 个索引位一起算
5. 没有模板的站点（比如 mibei77，文件名是 `12.0464bagtr.txt` 这种随机串）走深爬：翻最多 12 页分页，进最多 120 篇三个月内的文章逐个抽订阅
6. 8→24 线程并发拉订阅：`.txt` 走 base64 解码抽节点
7. 按"去掉 #备注 后的节点原文"去重；同名节点保留日期最新的那条，用于判断新旧

## 产出

- `sub/sub.txt` — 90 天全量，base64 整包（主订阅）
- `sub/fresh_b64.txt` — 只含 7 天内出现过的节点
- `sub/fresh.txt` — 同上，明文
- `sub/all.txt` — 90 天全量明文，一行一个
- `sub/clash_links.txt` — 抓到的 Clash 订阅原始地址（不转格式，只是记录）
- `sub/status.json` — 订阅数、抓取成功数、节点数、7 天节点数、最老节点日期

## 订阅地址

<!-- sub-begin -->

> 本段由工作流每次运行自动重写，请勿手改。最后更新 2026-12-23 11:44 UTC ｜ 抓取 48571 ｜ 探活 10167 ｜ 7 天内 11472 ｜ 安卓 300 ｜ 均延迟 127 ms

**主订阅（90 天全量）** — 已探活、按连接延迟排序，桌面端 v2rayN 用这个

```
https://gh-proxy.com/https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/sub.txt
https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/sub.txt
https://fastly.jsdelivr.net/gh/mcajun87/free-node-aggregator@main/sub/sub.txt
```

**安卓端订阅（精简）** — 精选 300 条，全部探活通过，单主机去重，手机上不卡

```
https://gh-proxy.com/https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/sub-mini.txt
https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/sub-mini.txt
https://fastly.jsdelivr.net/gh/mcajun87/free-node-aggregator@main/sub/sub-mini.txt
```

**副订阅（7 天内）** — 只要新鲜节点，约 2.5 MB，主订阅没更新时用它

```
https://gh-proxy.com/https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/fresh_b64.txt
https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/fresh_b64.txt
https://fastly.jsdelivr.net/gh/mcajun87/free-node-aggregator@main/sub/fresh_b64.txt
```

**Clash 订阅（YAML）** — 给 Clash Verge / FlClash / Mihomo 用，单主机去重、按延迟排序

```
https://gh-proxy.com/https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/clash.yaml
https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/clash.yaml
https://fastly.jsdelivr.net/gh/mcajun87/free-node-aggregator@main/sub/clash.yaml
```


**国内实测订阅** — 在本机网络探活 3000 条（输入 30265，均延迟 1268 ms，2026-12-23 09:06 CST 更新）

```
https://gh-proxy.com/https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/sub-cn.txt
https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/sub-cn.txt
https://fastly.jsdelivr.net/gh/mcajun87/free-node-aggregator@main/sub/sub-cn.txt
```

每个订阅给了 3 个入口，从上往下试。`gh-proxy.com` 国内可直连、实测最稳（10 MB 主订阅 3 秒下完）；`raw.githubusercontent.com` 更快但国内要挂代理；`fastly.jsdelivr.net` 只适合 3 MB 以内的小文件，主订阅这种 10 MB 的会被截断，别用它。
<!-- sub-end -->

## 本地测速

```
python3 rank.py
```

输出 `sub/ranked.txt`、`sub/best.txt`、`sub/best_b64.txt`。测速要在本地跑，云端 IP 握手时间不可信。

节点上万时别指望 v2rayN 一次全测：先订 `fresh_b64.txt`（一周内，几千个），测出来能用的再换全量。

## 注意

- wireguard 节点要 v2rayN 切 sing-box 内核，Xray 内核会跳过
- 别在这些节点上过 GitHub token、SSH 密码
