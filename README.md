# free-node-aggregator

把每天变地址的免费节点页聚合成一个固定订阅地址。

## 用法

编辑 sources.txt，一行一个源，支持两种：

- 列表页：https://example.com/（脚本自动抓页面上最新的 /YYYYMM/DD.xxx.txt）
- 直链：https://example.com/202611/11.xxxx.txt

每个源最多取最新 3 条链接，多个源自动合并、按 host:port 去重。

## 产出

- sub/sub.txt：base64 整包，作为订阅地址
- sub/all.txt：明文节点列表
- sub/status.json：源数、链接数、节点数、更新时间

订阅地址：

https://cdn.jsdelivr.net/gh/mcajun87/free-node-aggregator@main/sub/sub.txt

## 本地测速

WSL 里执行：

python3 rank.py

输出 sub/ranked.txt（全量按延迟排序）、sub/best.txt、sub/best_b64.txt（前 40 个可用节点）。

## 注意

- wireguard 节点需 v2rayN 切 sing-box 内核，Xray 内核会跳过
- GitHub runner 测出的延迟不代表本地网络，测速必须在本机跑
