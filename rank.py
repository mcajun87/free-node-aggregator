import base64
import json
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

TIMEOUT = 2.0
BEST = 40
WORKERS = 64
DEFAULT_PORT = {"vless": 443, "vmess": 443, "trojan": 443, "ss": 8388, "ssr": 8388,
                "hysteria2": 443, "hy2": 443, "tuic": 443, "wireguard": 51820}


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


def host_port(uri):
    try:
        u = urlparse(uri)
        scheme = (u.scheme or "").lower()
        if scheme == "vmess":
            obj = json.loads(unb64(uri[8:].split("#")[0]) or "{}")
            if obj.get("add") and obj.get("port"):
                return obj["add"], int(obj["port"])
            return None, None
        if scheme == "ss" and u.hostname is None:
            tail = uri.split("@")[-1].split("#")[0].split("/")[0]
            if ":" in tail:
                host, port = tail.rsplit(":", 1)
                return host, int(port)
            return None, None
        if u.hostname:
            return u.hostname, u.port or DEFAULT_PORT.get(scheme)
    except Exception:
        pass
    return None, None


def probe(uri):
    host, port = host_port(uri)
    if not host or not port:
        return None
    try:
        t0 = time.perf_counter()
        s = socket.create_connection((host, port), timeout=TIMEOUT)
        s.close()
        return round((time.perf_counter() - t0) * 1000)
    except Exception:
        return None


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "sub/all.txt"
    try:
        lines = [line.strip() for line in open(path, encoding="utf-8") if line.strip()]
    except FileNotFoundError:
        print(f"missing {path}")
        return 1
    if not lines:
        print("empty node list")
        return 1

    results = list(ThreadPoolExecutor(max_workers=WORKERS).map(probe, lines))
    ranked = sorted([(results[i], lines[i]) for i in range(len(lines)) if results[i] is not None],
                    key=lambda item: item[0])
    dead = len(lines) - len(ranked)

    top = ranked[:BEST]
    with open("sub/ranked.txt", "w", encoding="utf-8") as fh:
        for ms, uri in ranked:
            fh.write(f"{ms}\t{uri}\n")
    plain = "\n".join(uri for _, uri in top) + ("\n" if top else "")
    with open("sub/best.txt", "w", encoding="utf-8") as fh:
        fh.write(plain)
    with open("sub/best_b64.txt", "w", encoding="utf-8") as fh:
        fh.write(base64.b64encode(plain.encode("utf-8")).decode("ascii"))

    print(f"total {len(lines)} reachable {len(ranked)} dead {dead}")
    for i, (ms, uri) in enumerate(ranked[:15], 1):
        print(f"{i:>2}. {ms:>5}ms  {host_port(uri)[0]}")
    print("written sub/ranked.txt sub/best.txt sub/best_b64.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
