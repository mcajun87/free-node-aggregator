"""本机（国内网络）探活：拉当前主订阅 -> TCP 探活 -> 生成 sub/sub-cn.txt
用法：python3 probe_local.py    环境变量：CN_CAP（默认 3000）
"""
import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

import sync_nodes as sn

MIRRORS = [
    "https://gh-proxy.com/https://raw.githubusercontent.com/%s/main/sub/sub.txt",
    "https://gcore.jsdelivr.net/gh/%s@main/sub/sub.txt",
    "https://fastly.jsdelivr.net/gh/%s@main/sub/sub.txt",
]
API = "https://api.github.com/repos/%s/contents"
CN_CAP = int(os.environ.get("CN_CAP", "3000"))
UA = {"User-Agent": "cn-probe"}


def fetch(url, timeout=240):
    req = urllib.request.Request(url, headers=dict(sn.HDRS, **UA))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def load_nodes():
    blob = b""
    for mirror in MIRRORS:
        try:
            blob = fetch(mirror % sn.REPO)
            if blob:
                print("source", mirror.split("/gh/")[-1].split("https://")[-1][:70], len(blob))
                break
        except Exception as exc:
            print("mirror miss", exc)
    if not blob and os.path.exists("sub/sub.txt"):
        blob = open("sub/sub.txt", "rb").read()
        print("source local sub/sub.txt", len(blob))
    if not blob:
        raise SystemExit("no subscription available")
    blob = blob.strip()
    blob += b"=" * (-len(blob) % 4)
    text = base64.b64decode(blob).decode("utf-8", "ignore")
    return [line.strip() for line in text.splitlines() if "://" in line]


def token():
    if os.environ.get("GITHUB_TOKEN"):
        return os.environ["GITHUB_TOKEN"]
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True,
                              text=True).stdout.strip()
    except Exception:
        return ""


def push_one(path, message, tok, tries=4):
    """直连 api.github.com；GET 带时间戳绕过缓存，PUT 失败重取 sha 再试。"""
    url = (API % sn.REPO) + "/" + path
    content = base64.b64encode(open(path, "rb").read()).decode()
    for i in range(tries):
        try:
            req = urllib.request.Request(url + "?t=%d" % time.time(),
                                         headers={"Authorization": "Bearer " + tok,
                                                  "Accept": "application/vnd.github+json", **UA})
            try:
                sha = json.loads(urllib.request.urlopen(req, timeout=90).read()).get("sha")
            except urllib.error.HTTPError as exc:
                if exc.code != 404:  # 404 = 远端还没有这个文件，直接新建
                    raise
                sha = None
            body = {"message": message, "branch": "main", "content": content}
            if sha:
                body["sha"] = sha
            req = urllib.request.Request(url, data=json.dumps(body).encode(), method="PUT",
                                         headers={"Authorization": "Bearer " + tok,
                                                  "Accept": "application/vnd.github+json",
                                                  "Content-Type": "application/json", **UA})
            res = urllib.request.urlopen(req, timeout=240)
            print("push", path, res.status, "try", i)
            return True
        except urllib.error.HTTPError as exc:
            print("push retry", path, i, "HTTP", exc.code)
            time.sleep(3)
        except Exception as exc:
            print("push retry", path, i, "ERR", exc)
            time.sleep(3)
    print("push fail", path)
    return False


def push(paths, message):
    tok = token()
    if not tok:
        print("no github token, files kept locally")
        return
    for path in paths:
        push_one(path, message, tok)


def main():
    nodes = load_nodes()
    print("input", len(nodes))
    started = time.time()
    ms, stat = sn.probe_nodes(nodes, sn.PROBE_BUDGET)
    print("probe %.0fs %s" % (time.time() - started, json.dumps(stat, ensure_ascii=False)))

    kept = [u for u in nodes if sn.node_scheme(u) in sn.MINI_PREF and u in ms]
    kept.sort(key=lambda u: ms[u])
    seen = set()
    picked = []
    for u in kept:
        try:
            hp = sn.node_endpoint(u)
        except Exception:
            hp = None
        if not hp or hp in seen:
            continue
        seen.add(hp)
        picked.append(u)
        if len(picked) >= CN_CAP:
            break

    if len(picked) < 50:
        raise SystemExit("too few alive (%d), abort" % len(picked))

    os.makedirs("sub", exist_ok=True)
    body = ("\n".join(picked) + "\n").encode()
    open("sub/sub-cn.txt", "w", encoding="utf-8").write(base64.b64encode(body).decode())
    meta = {"nodes": len(picked), "input": len(nodes), "probed": stat["probed"],
            "alive_endpoints": stat["alive"], "avg_ms": stat["avg_ms"],
            "updated": time.strftime("%Y-%m-%d %H:%M CST", time.gmtime(time.time() + 8 * 3600))}
    open("sub/sub-cn.json", "w", encoding="utf-8").write(
        json.dumps(meta, ensure_ascii=False, indent=2))
    print(json.dumps(meta, ensure_ascii=False), "bytes", len(body))

    push(["sub/sub-cn.txt", "sub/sub-cn.json"], "probe: refresh china-ok feed from local network")


if __name__ == "__main__":
    sys.exit(main())
