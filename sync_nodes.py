import base64
import hashlib
import html as htmlmod
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

SOURCES = "sources.txt"
OUT_DIR = "sub"
HTTP_TIMEOUT = 40
MAX_PAGER = 10
MAX_ARTICLES = 32
PER_HOST_ARTICLES = 4
MAX_SUBS = 220
WORKERS = 8
DEADLINE = 1500
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
HDRS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

NODE = re.compile(r"(?:vless|vmess|ss|ssr|trojan|hysteria2|hy2|tuic|wireguard)://[^\s\"'<>\\]+")
SUB_FILE = re.compile(r"https?://[^\s\"'<>()\\]+?\.(?:txt|ya?ml)(?=[\s\"'<>()\\]|$)")
ANCHOR = re.compile(r"href=[\"']([^\"'#]+)[\"']", re.I)
PAGER = re.compile(r"(?:/page/\d+/?|\?page=\d+|\?paged=\d+|/page/\d+)")
ARTICLE = re.compile(
    r"(?:\.html?(?:\?.*)?$"
    r"|/\d{4}-\d{1,2}-\d{1,2}(?:[/-][^/]*)?/?$"
    r"|/archives?/\d+|/p/\d+|/post/\d+)"
)
NUMERIC_POST = re.compile(r"^https?://[^/]+/\d{2,6}/?$")
SKIP = re.compile(
    r"(user-sign|/login|/register|/signup|redirect_to|wp-login|/cart|/comment|/feed|/tag/"
    r"|about-us|disclaimer|privacy|contact|/client|/friend|/statement|/dmca|/donate"
    r"|/category/|/author/|/search|javascript:|mailto:|tel:)", re.I)

START = time.time()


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


def same_site(a, b):
    ha = (urlparse(a).hostname or "").lower().replace("www.", "")
    hb = (urlparse(b).hostname or "").lower().replace("www.", "")
    if not ha or not hb:
        return False
    return ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha)


def is_article(link):
    path = urlparse(link).path
    if ARTICLE.search(path):
        return True
    return bool(NUMERIC_POST.match(link.rstrip("/")))


def render_page(url):
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("render skip: playwright missing")
        return ""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"])
            page = browser.new_page(user_agent=UA, viewport={"width": 1400, "height": 1000})
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            for kw in ("点击", "展开", "显示", "获取", "订阅", "更多"):
                try:
                    loc = page.get_by_text(kw, exact=False)
                    for i in range(min(loc.count(), 8)):
                        try:
                            loc.nth(i).click(timeout=800)
                        except Exception:
                            pass
                except Exception:
                    pass
            page.wait_for_timeout(1200)
            content = page.content()
            browser.close()
            return content
    except Exception as exc:
        print(f"render fail {url} {exc}")
        return ""


def collect(raw, page_url, articles, pagers, subs, nodes):
    body = clean(raw)
    nodes.extend(extract_nodes(body))
    for href in ANCHOR.findall(body):
        if href.startswith(("javascript:", "mailto:", "#", "tel:")):
            continue
        link = urljoin(page_url, href)
        if not link.startswith("http") or not same_site(link, page_url):
            continue
        if SKIP.search(link):
            continue
        low = link.lower().split("?")[0]
        if low.endswith((".txt", ".yaml", ".yml")):
            if link not in subs:
                subs.append(link)
            continue
        if PAGER.search(link):
            if link not in pagers:
                pagers.append(link)
            continue
        if is_article(link):
            if link not in articles:
                articles.append(link)
    for link in SUB_FILE.findall(body):
        if link.startswith("http") and link not in subs:
            subs.append(link)


def art_key(url):
    path = urlparse(url).path
    d = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", path)
    if d:
        return (1, int(d.group(1)) * 10000 + int(d.group(2)) * 100 + int(d.group(3)), 0)
    nums = re.findall(r"\d+", path)
    return (0, 0, int(nums[-1]) if nums else 0)


def pick_articles(all_articles):
    by_host = {}
    for art in all_articles:
        by_host.setdefault((urlparse(art).hostname or "").lower(), []).append(art)
    ranked = {h: sorted(items, key=art_key, reverse=True) for h, items in by_host.items()}
    picked = []
    for i in range(PER_HOST_ARTICLES):
        for host, items in ranked.items():
            if len(picked) >= MAX_ARTICLES:
                return picked
            if i < len(items):
                picked.append(items[i])
    rest = sorted([a for a in all_articles if a not in picked], key=art_key, reverse=True)
    for art in rest:
        if len(picked) >= MAX_ARTICLES:
            break
        picked.append(art)
    return picked[:MAX_ARTICLES]


def main():
    if not os.path.exists(SOURCES):
        print("sources.txt missing")
        return 1
    sources = [ln.strip() for ln in open(SOURCES, encoding="utf-8")
               if ln.strip() and not ln.strip().startswith("#")]
    if not sources:
        print("sources.txt empty")
        return 1

    articles, pagers, subs, nodes = [], [], [], []

    for src in sources:
        if left() < 60:
            print("deadline reached at sources")
            break
        low = src.lower().split("?")[0]
        if low.endswith((".txt", ".yaml", ".yml")):
            if src not in subs:
                subs.append(src)
            print(f"src direct {src}")
            continue
        try:
            body = fetch(src)
            if "<html" not in body.lower() and "<a " not in body.lower():
                got = extract_nodes(body)
                if got:
                    nodes.extend(got)
                    print(f"src payload {src} nodes={len(got)}")
                    continue
            before = len(articles)
            collect(body, src, articles, pagers, subs, nodes)
            if len(articles) == before and not subs:
                rendered = render_page(src)
                if rendered:
                    collect(rendered, src, articles, pagers, subs, nodes)
            print(f"src ok {src} articles={len(articles)} pagers={len(pagers)} subs={len(subs)} nodes={len(nodes)}")
        except Exception as exc:
            print(f"src fail {src} {exc}")

    queue = [p for p in pagers]
    seen = set()
    followed = 0
    while queue and followed < MAX_PAGER and left() > 120:
        page_url = queue.pop(0)
        if page_url in seen:
            continue
        seen.add(page_url)
        try:
            body = fetch(page_url)
            collect(body, page_url, articles, pagers, subs, nodes)
            for link in pagers:
                if link not in seen and link not in queue:
                    queue.append(link)
            followed += 1
            print(f"pager ok {page_url} articles={len(articles)}")
        except Exception as exc:
            print(f"pager fail {page_url} {exc}")

    picked = pick_articles(list(dict.fromkeys(articles)))
    print(f"articles total {len(set(articles))} picked {len(picked)}")

    for art in picked:
        if left() < 90:
            print("deadline reached at articles")
            break
        try:
            body = fetch(art)
            before_sub, before_node = len(subs), len(nodes)
            collect(body, art, [], [], subs, nodes)
            if len(subs) == before_sub and len(nodes) == before_node:
                rendered = render_page(art)
                if rendered:
                    collect(rendered, art, [], [], subs, nodes)
            print(f"article ok {art} subs+={len(subs) - before_sub} nodes+={len(nodes) - before_node}")
        except Exception as exc:
            print(f"article fail {art} {exc}")

    clash = []
    targets = []
    for link in dict.fromkeys(subs):
        low = link.lower().split("?")[0]
        if low.endswith((".yaml", ".yml")):
            clash.append(link)
            continue
        targets.append(link)
    targets = targets[:MAX_SUBS]
    print(f"subs total {len(subs)} fetch {len(targets)} clash {len(clash)}")

    def pull(link):
        try:
            return link, extract_nodes(fetch(link)), ""
        except Exception as exc:
            return link, [], str(exc)

    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(pull, link) for link in targets]
        for fut in as_completed(futures):
            link, got, err = fut.result()
            done += 1
            if err:
                print(f"sub fail {link} {err}")
                continue
            nodes.extend(got)
            if got:
                print(f"sub ok {link} nodes={len(got)}")

    uniq = {}
    for uri in nodes:
        uniq.setdefault(hashlib.sha1(uri.split("#")[0].strip().encode("utf-8", "ignore")).hexdigest(), uri)
    all_nodes = list(uniq.values())

    os.makedirs(OUT_DIR, exist_ok=True)
    plain = "\n".join(all_nodes) + ("\n" if all_nodes else "")
    open(os.path.join(OUT_DIR, "all.txt"), "w", encoding="utf-8").write(plain)
    open(os.path.join(OUT_DIR, "sub.txt"), "w", encoding="utf-8").write(
        base64.b64encode(plain.encode("utf-8")).decode("ascii"))
    open(os.path.join(OUT_DIR, "clash_links.txt"), "w", encoding="utf-8").write(
        "\n".join(dict.fromkeys(clash)) + ("\n" if clash else ""))

    summary = {"sources": len(sources), "pagers": followed, "articles": len(picked),
               "sub_links": len(subs), "raw": len(nodes), "nodes": len(all_nodes),
               "clash_links": len(clash),
               "updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    open(os.path.join(OUT_DIR, "status.json"), "w", encoding="utf-8").write(
        json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
