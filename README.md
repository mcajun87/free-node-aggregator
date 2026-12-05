# free-node-aggregator

只给一个主页地址，自动找分页、自动进文章页、自动抽订阅链接，合并成一个固定订阅地址。

## 抓取逻辑

1. 打开 sources.txt 里的每个源
2. 从页面里收集三类链接：文章页（`/598.html`、`/free-node/2026-11-11-xxx.htm`、`/freenode/2026-12-05/`、`/872` 这类）、分页页（`/page/2`、`?page=2`）、订阅文件（`.txt` / `.yaml`）
3. 顺着分页往下翻（最多 10 页），继续收集文章
4. 文章按站点分组、每组取最新 4 篇并交错合并，总共最多 32 篇逐篇进入
5. 每篇里抓订阅链接；抓不到时用 Chromium 渲染页面并点击"点击/展开/显示/获取/订阅"等文案后再抓（对应折叠隐藏的链接）
6. 拉取所有订阅（8 线程并发，最多 220 条）：`.txt` 走 base64 解码抽节点，`.yaml` 单独记进 clash_links.txt
7. 按"去掉 #备注 后的节点原文"去重，输出

页面里的 `&#47;` 这类 HTML 转义会先还原再抽链接，因此正文里藏着的订阅地址也能拿到。

## 产出

- `sub/sub.txt` — base64 整包，订阅地址
- `sub/all.txt` — 明文节点，一行一个
- `sub/clash_links.txt` — 抓到的 Clash 订阅原始地址
- `sub/status.json` — 源数、分页数、文章数、订阅数、节点数、更新时间

## 订阅地址

raw 直连（推荐，取到的一定是当次结果）：

```
https://raw.githubusercontent.com/mcajun87/free-node-aggregator/main/sub/sub.txt
```

jsDelivr CDN（有缓存，可能落后一个版本）：

```
https://cdn.jsdelivr.net/gh/mcajun87/free-node-aggregator@main/sub/sub.txt
```

## 本地测速

```
python3 rank.py
```

输出 `sub/ranked.txt`、`sub/best.txt`、`sub/best_b64.txt`。测速要在本地跑，云端 IP 连出去握手时间不可信。

## 注意

- wireguard 节点要 v2rayN 切 sing-box 内核，Xray 内核会跳过
- 别在这些节点上过 GitHub token、SSH 密码
