import base64
import hashlib
import json
import os
import re
import sys
import time
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

SOURCES = "sources.txt"
OUT_DIR = "sub"
HTTP_TIMEOUT = 45
MAX_PAGER = 8
MAX_ARTICLES = 12
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

NODE = re.compile(r"(?:vless|vmess|ss|ssr|trojan|hysteria2|hy2|tuic|wireguard)://[^\s\"'<>\\]+")
SUB_FILE = re.compile(r"https?://[^\s\"'<>()\\]+?\.(?:txt|ya?ml)(?=[\s\"'<>()\\]|$)")
ANCHOR = re.compile(r"href=[\"']([^\"'#]+)[\"']", re.I)
PAGER = re.compile(r"(?:/page/\d+|\?page=\d+|\?paged=\d+|/page/\d+/)")
ARTICLE = re.compile(r"(?:/\d{1,6}\.html|/archives?/\d+|/p/\d+|/post/\d+)(?:\?|$)")
SKIP = re.compile(r"(user-sign|/login|/register|/signup|redirect_to|wp-login|/cart|/comment|/feed|/tag/)", re.I)


def fetch(url):
    last = None
    for _ in range(2):
        try:
            req = Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Accept-Language": "zh-CN,zh;q=0.9",
                                        "Referer": "https://www.mibei77.com/"})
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
    text = text.replace("&amp;", "&").replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("%0D%0A", "\n").replace("%0d%0a", "\n").replace("%0A", "\n").replace("%0a", "\n")


def extract_nodes(text):
    text = normalize(text)
    if "://" not in text:
        text = normalize(unb64(text))
    if "://" not in text:
        parts = []
        for line in text.splitlines():
            decoded = unb64(line)
            if decoded:
                parts.append(normalize(decoded))
        text = "\n".join(parts)
    return NODE.findall(text)


def base_site(url):
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}"


def same_site(a, b):
    ha = (urlparse(a).hostname or "").lower().replace("www.", "")
    hb = (urlparse(b).hostname or "").lower().replace("www.", "")
    if not ha or not hb:
        return False
    return ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha)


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
            html = page.content()
            browser.close()
            return html
    except Exception as exc:
        print(f"render fail {url} {exc}")
        return ""


def collect(html, page_url, articles, pagers, subs, nodes):
    nodes.extend(extract_nodes(html))
    for href in ANCHOR.findall(html):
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
        if PAGER.search(link) or re.search(r"page=\d", link):
            if link not in pagers:
                pagers.append(link)
            continue
        if ARTICLE.search(link):
            if link not in articles:
                articles.append(link)
    for link in SUB_FILE.findall(html):
        if link.startswith("http") and link not in subs:
            subs.append(link)


def article_rank(url):
    nums = re.findall(r"\d+", urlparse(url).path)
    return int(nums[-1]) if nums else 0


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
        low = src.lower().split("?")[0]
        if low.endswith((".txt", ".yaml", ".yml")):
            if src not in subs:
                subs.append(src)
            print(f"src direct {src}")
            continue
        try:
            html = fetch(src)
            if "<html" not in html.lower() and "<a " not in html.lower():
                got = extract_nodes(html)
                if got:
                    nodes.extend(got)
                    print(f"src payload {src} nodes={len(got)}")
                    continue
            before = len(articles)
            collect(html, src, articles, pagers, subs, nodes)
            if len(articles) == before and not subs:
                html = render_page(src)
                if html:
                    collect(html, src, articles, pagers, subs, nodes)
            print(f"src ok {src} articles={len(articles)} pagers={len(pagers)} subs={len(subs)}")
        except Exception as exc:
            print(f"src fail {src} {exc}")

    followed = 0
    queue = [p for p in pagers if same_site(p, sources[0])]
    seen = set()
    while queue and followed < MAX_PAGER:
        page_url = queue.pop(0)
        if page_url in seen:
            continue
        seen.add(page_url)
        try:
            html = fetch(page_url)
            collect(html, page_url, articles, pagers, subs, nodes)
            for link in pagers:
                if link not in seen and link not in queue and same_site(link, page_url):
                    queue.append(link)
            followed += 1
            print(f"pager ok {page_url} articles={len(articles)}")
        except Exception as exc:
            print(f"pager fail {page_url} {exc}")

    picked = sorted(set(articles), key=article_rank, reverse=True)[:MAX_ARTICLES]
    print(f"articles total {len(articles)} picked {len(picked)}")

    for art in picked:
        try:
            html = fetch(art)
            before_sub, before_node = len(subs), len(nodes)
            collect(html, art, [], [], subs, nodes)
            if len(subs) == before_sub and len(nodes) == before_node:
                html = render_page(art)
                if html:
                    collect(html, art, [], [], subs, nodes)
            print(f"article ok {art} subs+={len(subs) - before_sub} nodes+={len(nodes) - before_node}")
        except Exception as exc:
            print(f"article fail {art} {exc}")

    clash = []
    for link in list(dict.fromkeys(subs)):
        try:
            body = fetch(link)
        except Exception as exc:
            print(f"sub fail {link} {exc}")
            continue
        if link.lower().split("?")[0].endswith((".yaml", ".yml")):
            clash.append(link)
            print(f"yaml keep {link}")
            continue
        got = extract_nodes(body)
        nodes.extend(got)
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
        "\n".join(clash) + ("\n" if clash else ""))

    summary = {"sources": len(sources), "pagers": followed, "articles": len(picked),
               "sub_links": len(subs), "raw": len(nodes), "nodes": len(all_nodes),
               "updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    open(os.path.join(OUT_DIR, "status.json"), "w", encoding="utf-8").write(
        json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
