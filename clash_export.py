"""URI 订阅 -> Clash / Mihomo YAML 转换（输出可直接给 Clash Verge / FlClash / Mihomo 导入）

只做格式转换，不做可用性判断：调用方传入的应是已探活节点。
不支持 hysteria2 / tuic / wireguard 等需要独立内核字段的协议，遇到直接跳过。
"""
import base64
import json
import urllib.parse

CLASH_OK = {"vless", "vmess", "trojan", "ss", "ssr"}


def _unb64(text):
    text = text.strip()
    text += "=" * (-len(text) % 4)
    for fn in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            return fn(text).decode("utf-8", "ignore")
        except Exception:
            continue
    return ""


def _query(uri):
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(uri).query)
    return lambda key, default=None: (qs.get(key) or [default])[0]


BAD = {"", "none", "null", "nil", "undefined"}
FP_OK = {"chrome", "firefox", "safari", "ios", "android", "edge", "360", "qq", "random"}
# 只保留各家内核都认的传输层；xhttp / kcp / quic / splithttp 之类会让老内核整份配置报错，遇到直接跳过
NET_OK = {"ws", "grpc", "h2", "http", "httpupgrade"}


def _net(value):
    """返回 None 表示不支持、该节点应跳过；返回 "" 表示 tcp 无需写 network。"""
    text = _clean(value, "tcp").lower()
    if text in ("", "tcp", "original", "raw"):
        return ""
    return text if text in NET_OK else None


def _clean(value, fallback=None):
    """源站常写 host=None / sni=null，这类占位值统一回退。"""
    text = "" if value is None else str(value).strip()
    return fallback if text.lower() in BAD else text


def _fp(value):
    text = _clean(value, "chrome").lower()
    return text if text in FP_OK else "chrome"


def _vless(uri):
    p = urllib.parse.urlparse(uri)
    q = _query(uri)
    if not p.hostname or not p.username:
        return None
    node = {"type": "vless", "server": p.hostname, "port": p.port or 443,
            "uuid": urllib.parse.unquote(p.username), "udp": True}
    security = (q("security", "none") or "none").lower()
    net = _net(q("type"))
    if net is None:
        return None
    if net:
        node["network"] = net
    if net == "ws":
        node["ws-opts"] = {"path": _clean(q("path"), "/") or "/",
                           "headers": {"Host": _clean(q("host"), p.hostname)}}
    elif net == "grpc":
        node["grpc-opts"] = {"grpc-service-name": _clean(q("serviceName"), "")}
    if security in ("tls", "reality"):
        node["tls"] = True
        node["servername"] = _clean(q("sni"), None) or _clean(q("host"), None) or p.hostname
        node["skip-cert-verify"] = True
        node["client-fingerprint"] = _fp(q("fp"))
        if security == "reality":
            node["reality-opts"] = {"public-key": _clean(q("pbk"), ""),
                                    "short-id": _clean(q("sid"), "")}
    flow = _clean(q("flow"), "")
    if flow:
        node["flow"] = flow
    return node


def _vmess(uri):
    body = uri[8:].split("#")[0].strip()
    raw = _unb64(body)
    if not raw.startswith("{"):
        return None
    obj = json.loads(raw)
    host = str(obj.get("add", "")).strip()
    if not host:
        return None
    node = {"type": "vmess", "server": host, "port": int(obj.get("port") or 443),
            "uuid": str(obj.get("id", "")), "alterId": int(obj.get("aid") or 0),
            "cipher": obj.get("scy") or "auto", "udp": True}
    if str(obj.get("tls", "")).lower() == "tls":
        node["tls"] = True
        node["servername"] = (_clean(obj.get("sni"), None) or _clean(obj.get("host"), None)
                              or host)
        node["skip-cert-verify"] = True
    net = _net(obj.get("net"))
    if net is None:
        return None
    if net:
        node["network"] = net
    if net == "ws":
        node["ws-opts"] = {"path": _clean(obj.get("path"), "/") or "/",
                           "headers": {"Host": _clean(obj.get("host"), host)}}
    elif net == "grpc":
        node["grpc-opts"] = {"grpc-service-name": _clean(obj.get("path"), "")}
    return node


def _trojan(uri):
    p = urllib.parse.urlparse(uri)
    q = _query(uri)
    if not p.hostname or not p.username:
        return None
    node = {"type": "trojan", "server": p.hostname, "port": p.port or 443,
            "password": urllib.parse.unquote(p.username), "udp": True,
            "skip-cert-verify": True,
            "sni": _clean(q("sni"), None) or _clean(q("peer"), None) or p.hostname}
    net = _net(q("type"))
    if net is None:
        return None
    if net:
        node["network"] = net
    if net == "ws":
        node["ws-opts"] = {"path": _clean(q("path"), "/") or "/",
                           "headers": {"Host": _clean(q("host"), p.hostname)}}
    elif net == "grpc":
        node["grpc-opts"] = {"grpc-service-name": _clean(q("serviceName"), "")}
    return node


def _ss(uri):
    body = uri[5:].split("#")[0].split("?")[0]
    if "@" not in body:
        body = _unb64(body)
    if "@" not in body:
        return None
    userinfo, hostport = body.rsplit("@", 1)
    if ":" not in userinfo or ":" not in hostport:
        return None
    method, password = userinfo.split(":", 1)
    host, port = hostport.rsplit(":", 1)
    port = int(port)
    if not host or not method:
        return None
    return {"type": "ss", "server": host, "port": port, "cipher": method,
            "password": urllib.parse.unquote(password), "udp": True}


def _ssr(uri):
    raw = _unb64(uri[6:].split("#")[0])
    if not raw or raw.count(":") < 5:
        return None
    main, _, tail = raw.partition("/?")
    parts = main.split(":")
    if len(parts) < 6:
        return None
    host, port, protocol, method, obfs = parts[0], parts[1], parts[2], parts[3], parts[4]
    password = _unb64(":".join(parts[5:]))
    params = dict(urllib.parse.parse_qsl(tail))
    node = {"type": "ssr", "server": host, "port": int(port), "cipher": method,
            "password": password, "protocol": protocol, "obfs": obfs, "udp": True}
    obfsparam = params.get("obfsparam")
    protoparam = params.get("protoparam")
    if obfsparam:
        node["obfs-param"] = _unb64(obfsparam)
    if protoparam:
        node["protocol-param"] = _unb64(protoparam)
    return node


_PARSERS = {"vless": _vless, "vmess": _vmess, "trojan": _trojan, "ss": _ss, "ssr": _ssr}


def parse(uri):
    scheme = uri.split("://")[0].lower()
    fn = _PARSERS.get(scheme)
    if not fn:
        return None
    try:
        return fn(uri)
    except Exception:
        return None


def pick(kept, cap):
    """kept 已按延迟排序；每个主机保留一条，最多 cap 条。"""
    picked, seen = [], set()
    for item in kept:
        uri = item[0] if isinstance(item, (tuple, list)) else item
        scheme = uri.split("://")[0].lower()
        if scheme not in CLASH_OK:
            continue
        node = parse(uri)
        if not node:
            continue
        host = str(node.get("server", "")).lower()
        if not host or len(host) > 60 or host in seen:
            continue
        seen.add(host)
        picked.append((node, uri))
        if len(picked) >= cap:
            break
    return picked


def render(items, ms=None):
    ms = ms or {}
    lines = [
        "# 由 free-node-aggregator 自动生成，勿手改",
        "# 节点均已 TCP 探活，按连接延迟升序；协议：vless / vmess / trojan / ss / ssr",
        "",
        "mixed-port: 7890",
        "allow-lan: false",
        "mode: rule",
        "log-level: warning",
        "dns:",
        "  enable: true",
        "  ipv6: false",
        "  nameserver:",
        "    - 223.5.5.5",
        "    - 119.29.29.29",
        "    - https://doh.pub/dns-query",
        "",
        "proxies:",
    ]
    names = []
    for idx, (node, uri) in enumerate(items, 1):
        latency = ms.get(uri)
        name = "%s-%04d%s" % (node["type"], idx, "-%dms" % latency if latency else "")
        ordered = {"name": name}
        for key, val in node.items():
            if key != "name":
                ordered[key] = val
        lines.append("  - " + json.dumps(ordered, ensure_ascii=False))
        names.append(name)
    if not names:
        lines.append("  []")
    lines += [
        "",
        "proxy-groups:",
        "  - name: Proxy",
        "    type: select",
        "    proxies:",
        "      - Auto",
        "      - DIRECT",
        "  - name: Auto",
        "    type: url-test",
        "    url: http://www.gstatic.com/generate_204",
        "    interval: 300",
        "    tolerance: 50",
        "    proxies:",
    ]
    lines += ["      - " + json.dumps(n, ensure_ascii=False) for n in names] or ["      []"]
    lines += [
        "",
        "rules:",
        "  - GEOIP,CN,DIRECT",
        "  - MATCH,Auto",
        "",
    ]
    return "\n".join(lines)
