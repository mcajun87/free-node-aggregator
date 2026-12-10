import base64
import json
import os
import subprocess
import sys
import time
import urllib.request

import sync_nodes as sn

MIRRORS = [
    "https://fastly.jsdelivr.net/gh/%s@main/sub/sub.txt",
    "https://gcore.jsdelivr.net/gh/%s@main/sub/sub.txt",
    "https://gh-proxy.com/https://raw.githubusercontent.com/%s/main/sub/sub.txt",
]
API = "https://gh-proxy.com/https://api.github.com/repos/%s/contents"


def fetch(url, raw=False):
    req = urllib.request.Request(url, headers=sn.HDRS)
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def load_nodes():
    for path in ("sub/sub.txt",):
        if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
            blob = open(path, "rb").read()
            break
    else:
        blob = b""
    if not blob:
        for mirror in MIRRORS:
            try:
                blob = fetch(mirror % sn.REPO)
                break
            except Exception as exc:
                print("mirror miss", exc)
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
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
    except Exception:
        return ""


def push(paths, message):
    tok = token()
    if not tok:
        print("no github token, files kept locally")
        return
    for path in paths:
        url = (API % sn.REPO) + "/" + path
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + tok,
                                                   "Accept": "application/vnd.github+json"})
        try:
            remote = json.loads(urllib.request.urlopen(req, timeout=60).read())
            sha = remote.get("sha")
        except Exception:
            sha = None
        body = {"message": message, "branch": "main",
                "content": base64.b64encode(open(path, "rb").read()).decode()}
        if sha:
            body["sha"] = sha
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="PUT",
                                     headers={"Authorization": "Bearer " + tok,
                                              "Accept": "application/vnd.github+json",
                                              "Content-Type": "application/json"})
        try:
            res = urllib.request.urlopen(req, timeout=90)
            print("push", path, res.status)
        except Exception as exc:
            print("push fail", path, exc)


def main():
    nodes = load_nodes()
    print("input", len(nodes))
    started = time.time()
    ms, stat = sn.probe_nodes(nodes, sn.PROBE_BUDGET)
    kept = [u for u in nodes if sn.node_scheme(u) in sn.UDP_SCHEMES or u in ms]
    kept.sort(key=lambda u: (ms.get(u) is None, ms.get(u) or 0))
    print("probe %.0fs %s" % (time.time() - started, json.dumps(stat, ensure_ascii=False)))
    if len(kept) < 50:
        raise SystemExit("too few alive, abort")

    os.makedirs("sub", exist_ok=True)
    open("sub/sub-cn.txt", "w", encoding="utf-8").write(
        base64.b64encode(("\n".join(kept) + "\n").encode()).decode())
    meta = {"nodes": len(kept), "input": len(nodes), "probed": stat["probed"],
            "alive_endpoints": stat["alive"], "avg_ms": stat["avg_ms"],
            "updated": time.strftime("%Y-%m-%d %H:%M CST", time.gmtime(time.time() + 8 * 3600))}
    open("sub/sub-cn.json", "w", encoding="utf-8").write(json.dumps(meta, ensure_ascii=False, indent=2))
    print(json.dumps(meta, ensure_ascii=False))

    if os.path.exists("sub/status.json"):
        summary = json.load(open("sub/status.json", encoding="utf-8"))
        sn.update_readme(summary, summary.get("nodes_mini", 0))

    files = ["sub/sub-cn.txt", "sub/sub-cn.json"]
    if os.path.exists("README.md"):
        files.append("README.md")
    push(files, "probe: refresh china-ok feed from local network")


if __name__ == "__main__":
    sys.exit(main())
