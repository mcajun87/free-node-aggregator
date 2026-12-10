import base64
import collections

import clash_export
import datetime
import hashlib
import html as htmlmod
import json
import os
import re
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

SOURCES = "sources.txt"
OUT_DIR = "sub"
REPO = "mcajun87/free-node-aggregator"
MINI_MAX = int(os.environ.get("MINI_MAX", "300"))
PROBE_ON = os.environ.get("PROBE_ON", "1") == "1"
PROBE_WORKERS = int(os.environ.get("PROBE_WORKERS", "300"))
PROBE_TIMEOUT = float(os.environ.get("PROBE_TIMEOUT", "4"))
PROBE_TRIES = int(os.environ.get("PROBE_TRIES", "2"))
PROBE_BUDGET = int(os.environ.get("PROBE_BUDGET", "900"))
UDP_SCHEMES = {"hysteria2", "hy2", "tuic", "wireguard"}
MINI_PREF = ["trojan", "vless", "vmess", "ssr"]
MINI_SKIP = {"ss", "hysteria2", "hy2", "tuic", "wireguard"}
CLASH_MAX = int(os.environ.get("CLASH_MAX", "1200"))
HTTP_TIMEOUT = 20
DAYS = int(os.environ.get("SYNC_DAYS", "90"))
PAGER_SHALLOW = 2
PAGER_DEEP = 12
MAX_SAMPLE_PER_HOST = 3
MAX_ARTICLES_PER_HOST = 120
MAX_SUBS = 6000
WORKERS = 24
DEADLINE = int(os.environ.get("SYNC_DEADLINE", "2100"))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
HDRS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

TODAY = datetime.date.today()
FRESH = TODAY - datetime.timedelta(days=7)
CUTOFF = TODAY - datetime.timedelta(days=DAYS)
START = time.time()

NODE = re.compile(r"(?:vless|vmess|ss|ssr|trojan|hysteria2|hy2|tuic|wireguard)://[^\s\"'<>\\]+")
SUB_FILE = re.compile(r"https?://[^\s\"'<>()\\]+?\.(?:txt|ya?ml)(?=[\s\"'<>()\\]|$)")
ANCHOR = re.compile(r"href=[\"']([^\"'#]+)[\"']", re.I)
PAGER = re.compile(r"(?:/page/\d+/?|\?page=\d+|\?paged=\d+)")
ARTICLE = re.compile(r"(?:\.html?(?:\?.*)?$|/\d{4}-\d{1,2}-\d{1,2}(?:[/-][^/]*)?/?$|/archives?/\d+|/p/\d+|/post/\d+)")
NUMERIC_POST = re.compile(r"^https?://[^/]+/\d{2,6}/?$")
SKIP = re.compile(
    r"(user-sign|/login|/register|/signup|redirect_to|wp-login|/cart|/comment|/feed|/tag/"
    r"|about-us|disclaimer|privacy|contact|/client|/friend|/statement|/dmca|/donate"
    r"|/category/|/author/|/search|javascript:|mailto:|tel:)", re.I)


def left():
    return DEADLINE - (time.time() - START)


def fetch(url):
    last = None
    for _ in range(2):
        try:
            req = Request(url, headers=HDRS)
            with urlopen(req, timeout=HTTP_TIMEOUT) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as exc:
            last = exc
            time.sleep(1)
    raise last


def unb64(text):
    t = "".join(text.split())
    if len(t) < 16:
        return ""
    t += "=" * (-len(t) % 4)
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            out = decoder(t).decode("utf-8", "ignore")
        except Exception:
            continue
        if "://" in out:
            return out
    return ""


def normalize(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("%0D%0A", "\n").replace("%0d%0a", "\n").replace("%0A", "\n").replace("%0a", "\n")


def clean(html):
    return normalize(htmlmod.unescape(html))


def extract_nodes(text):
    text = clean(text)
    if "://" not in text:
        text = clean(unb64(text))
    if "://" not in text:
        parts = []
        for line in text.splitlines():
            decoded = unb64(line)
            if decoded:
                parts.append(clean(decoded))
        text = "\n".join(parts)
    return NODE.findall(text)


def date_of(text):
    for pattern in (r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)", r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})"):
        m = re.search(pattern, text)
        if m:
            try:
                return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                return None
    return None


def host_of(url):
    return (urlparse(url).hostname or "").lower()


def same_site(a, b):
    ha = host_of(a).replace("www.", "")
    hb = host_of(b).replace("www.", "")
    if not ha or not hb:
        return False
    return ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha)


def is_article(link):
    path = urlparse(link).path
    if ARTICLE.search(path):
        return True
    return bool(NUMERIC_POST.match(link.rstrip("/")))


def art_key(url):
    path = urlparse(url).path
    d = re.search(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", path)
    if d:
        return (1, int(d.group(1)) * 10000 + int(d.group(2)) * 100 + int(d.group(3)), 0)
    nums = re.findall(r"\d+", path)
    return (0, 0, int(nums[-1]) if nums else 0)


def date_template(url):
    u = url.split("?")[0].split("#")[0]
    if re.search(r"(?<!\d)20\d{6}(?!\d)", u):
        t = re.sub(r"(?<!\d)20\d{6}(?!\d)", "{Y}{M}{D}", u, count=1)
        t = re.sub(r"/20\d{2}/\d{1,2}/", "/{Y}/{M}/", t, count=1)
        return re.sub(r"/(\d)-{Y}", "/{I}-{Y}", t, count=1)
    if re.search(r"/20\d{2}/\d{1,2}/", u):
        t = re.sub(r"/20\d{2}/\d{1,2}/", "/{Y}/{M}/", u, count=1)
        t = re.sub(r"/(\d{2})-", "/{D}-", t, count=1)
        return t if "{" in t else ""
    return ""


def fill(template, day, idx=0):
    return (template.replace("{I}", str(idx))
            .replace("{Y}", f"{day.year:04d}")
            .replace("{M}", f"{day.month:02d}")
            .replace("{D}", f"{day.day:02d}"))


def expand(template):
    indexes = range(6) if "{I}" in template else [0]
    for offset in range(DAYS):
        day = TODAY - datetime.timedelta(days=offset)
        for idx in indexes:
            yield fill(template, day, idx)


def scan(html_body, page_url, arts, pagers, subs, clash):
    body = clean(html_body)
    for href in ANCHOR.findall(body):
        if href.startswith(("javascript:", "mailto:", "#", "tel:")):
            continue
        link = urljoin(page_url, href)
        if not link.startswith("http") or not same_site(link, page_url):
            continue
        if SKIP.search(link):
            continue
        low = link.lower().split("?")[0]
        if low.endswith((".yaml", ".yml")):
            clash.add(link)
            continue
        if low.endswith(".txt"):
            subs.add(link)
            continue
        if PAGER.search(link):
            pagers.add(link)
            continue
        if is_article(link):
            arts.add(link)
    for link in SUB_FILE.findall(body):
        if not link.startswith("http"):
            continue
        if link.lower().split("?")[0].endswith((".yaml", ".yml")):
            clash.add(link)
        else:
            subs.add(link)


def node_scheme(uri):
    return uri.split("://")[0].lower()


def probe_host(uri):
    try:
        h = urlparse(uri).hostname or ""
    except Exception:
        return ""
    return h.lower()


def node_endpoint(uri):
    scheme = node_scheme(uri)
    try:
        if scheme == "vmess":
            body = uri[8:].split("#")[0].strip()
            body += "=" * (-len(body) % 4)
            obj = json.loads(base64.b64decode(body).decode("utf-8", "ignore"))
            return (str(obj.get("add", "")).lower(), int(obj.get("port", 0)))
        if scheme == "ss":
            body = uri[5:].split("#")[0]
            if "@" not in body:
                body += "=" * (-len(body) % 4)
                body = base64.b64decode(body).decode("utf-8", "ignore")
            host, port = body.rsplit("@", 1)[1].rsplit(":", 1)
            return (host.lower(), int(port.split("/")[0]))
        if scheme == "ssr":
            body = uri[6:].split("#")[0]
            body += "=" * (-len(body) % 4)
            parts = base64.b64decode(body).decode("utf-8", "ignore").split(":")
            return (parts[0].lower(), int(parts[1]))
        p = urlparse(uri)
        if not p.hostname:
            return None
        return (p.hostname.lower(), p.port or 443)
    except Exception:
        return None


def tcp_ping(hp, timeout):
    start = time.time()
    try:
        sock = socket.create_connection(hp, timeout=timeout)
        sock.close()
        return int((time.time() - start) * 1000)
    except Exception:
        return None


def probe_nodes(uris, budget):
    endpoints = {}
    for uri in uris:
        if node_scheme(uri) in UDP_SCHEMES:
            continue
        hp = node_endpoint(uri)
        if not hp or not hp[0] or not hp[1]:
            continue
        endpoints.setdefault(hp, []).append(uri)

    targets = list(endpoints)
    deadline = time.time() + budget

    def sweep(batch, conc, tmo):
        res = {}
        with ThreadPoolExecutor(max_workers=conc) as ex:
            futs = {ex.submit(tcp_ping, hp, tmo): hp for hp in batch}
            for fut in as_completed(futs):
                res[futs[fut]] = fut.result()
                if time.time() > deadline:
                    for rest in futs:
                        rest.cancel()
                    break
        return res

    first = sweep(targets, PROBE_WORKERS, PROBE_TIMEOUT)
    retry = [hp for hp, v in first.items() if v is None]
    if retry and PROBE_TRIES > 1:
        first.update(sweep(retry, max(50, PROBE_WORKERS // 4), PROBE_TIMEOUT))

    ok = {hp: v for hp, v in first.items() if v is not None}
    out = {}
    for hp, users in endpoints.items():
        if hp in ok:
            for uri in users:
                out[uri] = ok[hp]
    avg = int(sum(ok.values()) / len(ok)) if ok else None
    stat = {"probed": len(targets), "alive": len(ok),
            "dead": len(targets) - len(ok), "avg_ms": avg}
    print("probe %s" % json.dumps(stat, ensure_ascii=False))
    return out, stat


def build_mini(fresh_nodes, limit):
    buckets = collections.OrderedDict((s, []) for s in MINI_PREF)
    other = []
    for uri in fresh_nodes:
        s = node_scheme(uri)
        if s in MINI_SKIP:
            continue
        if s in buckets:
            buckets[s].append(uri)
        else:
            other.append(uri)

    picked, seen = [], set()

    def take(pool):
        while pool:
            uri = pool.pop(0)
            h = probe_host(uri)
            if not h or len(h) > 60 or h in seen:
                continue
            seen.add(h)
            return uri
        return None

    while len(picked) < limit:
        progressed = False
        for s in list(buckets.keys()) + ["other"]:
            if len(picked) >= limit:
                break
            pool = other if s == "other" else buckets[s]
            uri = take(pool)
            if uri:
                picked.append(uri)
                progressed = True
        if not progressed:
            break
    return picked


def render_sub_block(summary, mini_count):
    def trio(name):
        raw = "https://raw.githubusercontent.com/%s/main/sub/%s" % (REPO, name)
        return [
            "https://gh-proxy.com/" + raw,
            raw,
            "https://fastly.jsdelivr.net/gh/%s@main/sub/%s" % (REPO, name),
        ]

    out = ["<!-- sub-begin -->", ""]
    out.append(
        "> 本段由工作流每次运行自动重写，请勿手改。最后更新 %s ｜ 抓取 %d ｜ 探活 %d ｜ 7 天内 %d ｜ 安卓 %d ｜ 均延迟 %s ms"
        % (summary["updated"], summary["nodes"], summary.get("nodes_alive", 0),
           summary["nodes_fresh7"], mini_count, summary.get("probe_avg_ms"))
    )
    out.append("")
    for title, note, name in (
        ("主订阅（90 天全量）", "已探活、按连接延迟排序，桌面端 v2rayN 用这个", "sub.txt"),
        ("安卓端订阅（精简）", "精选 %d 条，全部探活通过，单主机去重，手机上不卡" % mini_count, "sub-mini.txt"),
        ("副订阅（7 天内）", "只要新鲜节点，约 2.5 MB，主订阅没更新时用它", "fresh_b64.txt"),
        ("Clash 订阅（YAML）", "给 Clash Verge / FlClash / Mihomo 用，单主机去重、按延迟排序", "clash.yaml"),
    ):
        if not os.path.exists(os.path.join(OUT_DIR, name)):
            continue
        out.append("**%s** — %s" % (title, note))
        out.append("")
        out.append("```")
        out += trio(name)
        out.append("```")
        out.append("")
    cn_meta = "sub/sub-cn.json"
    if os.path.exists(cn_meta):
        meta = json.load(open(cn_meta, encoding="utf-8"))
        out.append("")
        out.append("**国内实测订阅** — 在本机网络探活 %d 条（输入 %d，均延迟 %s ms，%s 更新）"
                   % (meta.get("nodes", 0), meta.get("input", 0), meta.get("avg_ms"), meta.get("updated")))
        out.append("")
        out.append("```")
        out += trio("sub-cn.txt")
        out.append("```")
        out.append("")

    out.append(
        "每个订阅给了 3 个入口，从上往下试。`gh-proxy.com` 国内可直连、实测最稳（10 MB 主订阅 3 秒下完）；"
        "`raw.githubusercontent.com` 更快但国内要挂代理；"
        "`fastly.jsdelivr.net` 只适合 3 MB 以内的小文件，"
        "主订阅这种 10 MB 的会被截断，别用它。"
    )
    out.append("<!-- sub-end -->")
    return "\n".join(out)


def update_readme(summary, mini_count):
    if not os.path.exists("README.md"):
        return
    readme = open("README.md", encoding="utf-8").read()
    block = render_sub_block(summary, mini_count)
    if "<!-- sub-begin -->" in readme and "<!-- sub-end -->" in readme:
        readme = re.sub(r"<!-- sub-begin -->.*?<!-- sub-end -->", block, readme, flags=re.S)
    else:
        readme = readme.rstrip() + "\n\n## 订阅地址\n\n" + block + "\n"
    open("README.md", "w", encoding="utf-8").write(readme)


def main():
    if not os.path.exists(SOURCES):
        print("sources.txt missing")
        return 1
    sources = [ln.strip() for ln in open(SOURCES, encoding="utf-8")
               if ln.strip() and not ln.strip().startswith("#")]
    if not sources:
        print("sources.txt empty")
        return 1

    arts, pagers, subs = set(), set(), set()
    clash = set()
    inline = []
    page_sources = []
    for src in sources:
        low = src.lower().split("?")[0]
        if low.endswith((".txt", ".yaml", ".yml")) or "/api/" in low:
            subs.add(src)
        else:
            page_sources.append(src)

    def load_page(url):
        try:
            return url, fetch(url), None
        except Exception as exc:
            return url, "", str(exc)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for url, body, err in [f.result() for f in [pool.submit(load_page, s) for s in page_sources]]:
            if err:
                print(f"src fail {url} {err}")
                continue
            if "<html" not in body.lower() and "<a " not in body.lower():
                got = extract_nodes(body)
                if got:
                    inline.extend(got)
                    print(f"src payload {url} nodes={len(got)}")
                    continue
            scan(body, url, arts, pagers, subs, clash)
            print(f"src ok {url} articles={len(arts)} pagers={len(pagers)}")

    hosts = sorted(set(host_of(a) for a in arts))
    per_host_pagers = collections.defaultdict(list)
    for p in pagers:
        per_host_pagers[host_of(p)].append(p)
    for h in per_host_pagers:
        per_host_pagers[h].sort(key=lambda u: (len(u), u))

    shallow = []
    for h in hosts:
        shallow.extend(per_host_pagers.get(h, [])[:PAGER_SHALLOW])
    shallow = list(dict.fromkeys(shallow))

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for url, body, err in [f.result() for f in [pool.submit(load_page, s) for s in shallow]]:
            if err:
                print(f"pager fail {url} {err}")
                continue
            scan(body, url, arts, pagers, subs, clash)
    print(f"shallow pages {len(shallow)} articles={len(arts)}")

    by_host = collections.defaultdict(list)
    for a in arts:
        by_host[host_of(a)].append(a)

    sample_targets = []
    for h, items in by_host.items():
        sample_targets.extend(sorted(items, key=art_key, reverse=True)[:MAX_SAMPLE_PER_HOST])

    def grab(url):
        try:
            body = fetch(url)
            found = set()
            scan(body, url, set(), set(), found, clash)
            return url, found, None
        except Exception as exc:
            return url, set(), str(exc)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for article, found, err in [f.result() for f in [pool.submit(grab, a) for a in sample_targets]]:
            if err:
                print(f"sample fail {article} {err}")
                continue
            subs.update(found)

    templates = collections.defaultdict(set)
    for s in subs:
        t = date_template(s)
        if t:
            templates[host_of(s)].add(t)
    print(f"templates {sum(len(v) for v in templates.values())} hosts={len(templates)}")

    def probe(t):
        url = fill(t, TODAY - datetime.timedelta(days=1))
        try:
            body = fetch(url)
            return t, len(body.strip()) >= 40
        except Exception:
            return t, False

    valid = []
    all_t = [(h, t) for h, ts in templates.items() for t in sorted(ts)]
    if all_t:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for t, ok in [f.result() for f in [pool.submit(probe, t) for _, t in all_t]]:
                if ok:
                    valid.append(t)
                else:
                    print(f"probe dead {t}")
    print(f"valid templates {len(valid)}/{len(all_t)}")

    expanded = 0
    for t in sorted(valid):
        for u in expand(t):
            if len(subs) >= MAX_SUBS:
                break
            if u not in subs:
                subs.add(u)
                expanded += 1
    print(f"expanded {expanded} subs={len(subs)}")

    covered = set(host_of(t) for t in valid)
    no_template_hosts = []
    for h in by_host:
        base = h.replace("www.", "")
        if any(base == c.replace("www.", "") or base.endswith("." + c.replace("www.", ""))
               or c.replace("www.", "").endswith("." + base) for c in covered):
            continue
        no_template_hosts.append(h)

    if no_template_hosts:
        deep_pages = []
        for h in no_template_hosts:
            deep_pages.extend([p for p in per_host_pagers.get(h, []) if p not in shallow][:PAGER_DEEP])
        deep_pages = list(dict.fromkeys(deep_pages))
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for url, body, err in [f.result() for f in [pool.submit(load_page, s) for s in deep_pages]]:
                if err:
                    continue
                scan(body, url, arts, pagers, subs, clash)
        print(f"deep pages {len(deep_pages)} articles={len(arts)}")

        pending = []
        for h in no_template_hosts:
            items = [a for a in by_host[h] if date_of(a) is None or date_of(a) >= CUTOFF]
            pending.extend(sorted(items, key=art_key, reverse=True)[:MAX_ARTICLES_PER_HOST])

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for article, found, err in [f.result() for f in [pool.submit(grab, a) for a in pending]]:
                if err:
                    continue
                subs.update(found)
        print(f"deep articles {len(pending)} subs={len(subs)}")

    targets = sorted(subs)[:MAX_SUBS]
    clash = sorted(clash)[:300]
    print(f"subs total {len(subs)} fetch {len(targets)} yaml {len(clash)}")

    records = [(uri, None) for uri in inline]
    ok = 0

    def pull(link):
        try:
            return link, extract_nodes(fetch(link)), None
        except Exception as exc:
            return link, [], str(exc)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(pull, link) for link in targets]
        for fut in as_completed(futures):
            link, got, err = fut.result()
            if err:
                continue
            ok += 1
            stamp = date_of(link)
            records.extend((uri, stamp) for uri in got)
    print(f"subs fetched {ok}/{len(targets)} raw={len(records)}")

    uniq = {}
    for uri, stamp in records:
        key = hashlib.sha1(uri.split("#")[0].strip().encode("utf-8", "ignore")).hexdigest()
        cur = uniq.get(key)
        if cur is None or (stamp and (cur[1] is None or stamp > cur[1])):
            uniq[key] = (uri, stamp)

    all_nodes = list(uniq.values())

    probe_ms, probe_stat = {}, {}
    kept = list(all_nodes)
    if PROBE_ON:
        probe_ms, probe_stat = probe_nodes([u for u, _ in all_nodes], PROBE_BUDGET)
        rate = probe_stat["alive"] / probe_stat["probed"] if probe_stat["probed"] else 1
        if rate < 0.05:
            probe_stat["aborted"] = True
        else:
            kept = [(u, d) for u, d in all_nodes
                    if node_scheme(u) in UDP_SCHEMES or u in probe_ms]

    kept.sort(key=lambda it: (probe_ms.get(it[0]) is None, probe_ms.get(it[0]) or 0))
    fresh_nodes = [u for u, d in kept if d is None or d >= FRESH]

    os.makedirs(OUT_DIR, exist_ok=True)

    def dump(name, items):
        plain = "\n".join(items) + ("\n" if items else "")
        open(os.path.join(OUT_DIR, name), "w", encoding="utf-8").write(plain)
        return plain

    plain_all = dump("all.txt", [u for u, _ in kept])
    open(os.path.join(OUT_DIR, "sub.txt"), "w", encoding="utf-8").write(
        base64.b64encode(plain_all.encode("utf-8")).decode("ascii"))
    plain_fresh = dump("fresh.txt", fresh_nodes)
    open(os.path.join(OUT_DIR, "fresh_b64.txt"), "w", encoding="utf-8").write(
        base64.b64encode(plain_fresh.encode("utf-8")).decode("ascii"))

    mini_nodes = build_mini(fresh_nodes, MINI_MAX)
    plain_mini = dump("mini.txt", mini_nodes)
    open(os.path.join(OUT_DIR, "sub-mini.txt"), "w", encoding="utf-8").write(
        base64.b64encode(plain_mini.encode("utf-8")).decode("ascii"))
    dump("clash_links.txt", clash)
    clash_items = clash_export.pick(kept, CLASH_MAX)
    open(os.path.join(OUT_DIR, "clash.yaml"), "w", encoding="utf-8").write(
        clash_export.render(clash_items, probe_ms))
    print("clash yaml %d" % len(clash_items))

    dates = [d for _, d in all_nodes if d]
    summary = {
        "sources": len(sources),
        "sub_links": len(subs),
        "subs_fetched": ok,
        "nodes": len(all_nodes),
        "nodes_fresh7": len(fresh_nodes),
        "nodes_alive": probe_stat.get("alive", 0),
        "nodes_dropped": len(all_nodes) - len(kept),
        "probe_avg_ms": probe_stat.get("avg_ms"),
        "days_window": DAYS,
        "oldest_node_date": min(dates).isoformat() if dates else None,
        "updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
    }
    summary["nodes_mini"] = len(mini_nodes)
    open(os.path.join(OUT_DIR, "status.json"), "w", encoding="utf-8").write(
        json.dumps(summary, ensure_ascii=False, indent=2))
    update_readme(summary, len(mini_nodes))
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
