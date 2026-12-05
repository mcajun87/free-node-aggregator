import base64
import hashlib
import json
import os
import re
import sys
import time
from urllib.parse import urlparse
from urllib.request import Request, urlopen

SOURCES = "sources.txt"
OUT_DIR = "sub"
HTTP_TIMEOUT = 20
MAX_LINKS_PER_SOURCE = 3
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

DATED_LINK = re.compile(r"https?://[^\s\"'<>|()]+/\d{6}/\d{1,3}\.[A-Za-z0-9_\-]+\.[A-Za-z0-9]{2,6}")
ANY_TXT = re.compile(r"https?://[^\s\"'<>|()]+\.txt")
NODE = re.compile(r"(?:vless|vmess|ss|ssr|trojan|hysteria2|hy2|tuic|wireguard)://[^\s\"'<>]+")


def fetch(url):
    req = Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Accept-Language": "zh-CN,zh;q=0.9"})
    with urlopen(req, timeout=HTTP_TIMEOUT) as r:
        return r.read().decode("utf-8", "ignore")


def unb64(text):
    t = "".join(text.split())
    if not t:
        return ""
    t += "=" * (-len(t) % 4)
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            return decoder(t).decode("utf-8", "ignore")
        except Exception:
            continue
    return ""


def normalize(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("%0D%0A", "\n").replace("%0d%0a", "\n").replace("%0A", "\n").replace("%0a", "\n")


def extract_nodes(text):
    text = normalize(text)
    if "://" not in text:
        decoded = unb64(text)
        if decoded:
            text = normalize(decoded)
    if "://" not in text:
        parts = []
        for line in text.splitlines():
            decoded = unb64(line)
            if decoded:
                parts.append(normalize(decoded))
        text = "\n".join(parts)
    return NODE.findall(text)


def node_key(uri):
    try:
        u = urlparse(uri)
        if u.scheme == "vmess":
            body = uri[8:].split("#")[0]
            obj = json.loads(unb64(body) or "{}")
            if obj.get("add") and obj.get("port"):
                return f"{obj['add']}:{obj['port']}"
        if u.hostname and u.port:
            return f"{u.hostname}:{u.port}"
    except Exception:
        pass
    return hashlib.sha1(uri.encode("utf-8", "ignore")).hexdigest()


def main():
    if not os.path.exists(SOURCES):
        print("sources.txt missing")
        return 1
    pages = [line.strip() for line in open(SOURCES, encoding="utf-8")
             if line.strip() and not line.strip().startswith("#")]
    if not pages:
        print("sources.txt empty")
        return 1

    links = []
    for page in pages:
        if page.lower().split("?")[0].endswith(".txt"):
            links.append(page)
            print(f"page ok {page} direct")
            continue
        try:
            html = fetch(page)
        except Exception as exc:
            print(f"page fail {page} {exc}")
            continue
        found = DATED_LINK.findall(html) or ANY_TXT.findall(html)
        seen = []
        for link in found:
            if link not in seen:
                seen.append(link)
        links.extend(seen[:MAX_LINKS_PER_SOURCE])
        print(f"page ok {page} links={len(seen)}")

    nodes = []
    for link in links:
        try:
            body = fetch(link)
        except Exception as exc:
            print(f"link fail {link} {exc}")
            continue
        got = extract_nodes(body)
        nodes.extend(got)
        print(f"link ok {link} nodes={len(got)}")

    uniq = {}
    for uri in nodes:
        uniq.setdefault(node_key(uri), uri)
    all_nodes = list(uniq.values())

    os.makedirs(OUT_DIR, exist_ok=True)
    plain = "\n".join(all_nodes) + ("\n" if all_nodes else "")
    open(os.path.join(OUT_DIR, "all.txt"), "w", encoding="utf-8").write(plain)
    open(os.path.join(OUT_DIR, "sub.txt"), "w", encoding="utf-8").write(
        base64.b64encode(plain.encode("utf-8")).decode("ascii"))

    summary = {"sources": len(pages), "links": len(links), "nodes": len(all_nodes),
               "updated": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())}
    open(os.path.join(OUT_DIR, "status.json"), "w", encoding="utf-8").write(
        json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
