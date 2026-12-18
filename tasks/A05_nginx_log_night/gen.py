"""Generator for A05: two web servers behind a load balancer, rotated nginx logs.

Truth is computed from the generated events (constructive), never from the files.
"""
from __future__ import annotations

import datetime as dt
import gzip
import io
from collections import Counter
from urllib.parse import quote
from pathlib import Path

from lib.common import rng, write

UTC = dt.timezone.utc
CST = dt.timezone(dt.timedelta(hours=8))
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

START = dt.datetime(2026, 12, 13, 14, 0, tzinfo=UTC)
END = dt.datetime(2026, 12, 14, 3, 30, tzinfo=UTC)
W0 = dt.datetime(2026, 12, 13, 18, 0, tzinfo=UTC)      # 北京时间 12-14 02:00
W1 = W0 + dt.timedelta(hours=1)
LBS = ["10.0.0.2", "10.0.0.3"]
CDN_HOPS = ["172.16.8.21", "172.16.8.22", "172.16.9.4"]
UAS = [
    "Mozilla/5.0 (iPhone; CPU iPhone OS 19_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/141.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_2) AppleWebKit/605.1.15 Version/19.1 Safari/605.1.15",
    "Mozilla/5.0 (Linux; Android 16; Pixel 9) AppleWebKit/537.36 Chrome/141.0 Mobile Safari/537.36",
]


def params(seed: int) -> dict:
    r = rng(seed, "params")
    crawler = f"203.0.113.{r.randint(20, 220)}"
    decoy = f"198.51.100.{r.randint(20, 220)}"
    return {
        "tz_change": W0 + dt.timedelta(minutes=r.randint(24, 36), seconds=r.randint(0, 59)),
        "rot1": W0 + dt.timedelta(minutes=r.randint(36, 44), seconds=r.randint(0, 59)),
        "rot2": dt.datetime(2026, 12, 13, 22, 0, tzinfo=UTC),
        "crawler": crawler,
        "decoy": decoy,
        "n_export_early": r.randint(250, 290),
        "n_export_late": r.randint(10, 20),
        "n_search_early": r.randint(30, 45),
        "n_search_late": r.randint(100, 120),
        "n_crawler": r.randint(560, 640),
        "n_decoy": r.randint(650, 760),
        "n_upload_decoy": r.randint(380, 440),
    }


def _client(r) -> str:
    return f"{r.choice([36, 58, 111, 112, 113, 114, 117, 120, 123, 183])}.{r.randint(1, 254)}.{r.randint(1, 254)}.{r.randint(1, 254)}"


def _xff(r, ip: str) -> str:
    return f"{ip}, {r.choice(CDN_HOPS)}" if r.random() < 0.3 else ip


def _upstream(r, rt: float) -> str:
    """nginx $upstream_response_time: ', ' between retried servers, ' : ' after an internal redirect."""
    x = r.random()
    if x < 0.06 and rt > 0.05:
        a = round(rt * r.uniform(0.3, 0.6), 3)
        b = round(max(rt - a - 0.003, 0.001), 3)
        return f"{a:.3f}, {b:.3f}"
    if x < 0.075 and rt > 0.05:
        a = round(rt * r.uniform(0.2, 0.4), 3)
        b = round(max(rt - a - 0.002, 0.001), 3)
        return f"{a:.3f} : {b:.3f}"
    return f"{max(rt - 0.001, 0.0):.3f}"


def _api_path(r, kind: str) -> tuple[str, str]:
    if kind == "search":
        q = r.choice(["耳机", "keyboard", "显示器", "u盘", "phone+case", "充电宝", "mouse", "背包"])
        return "GET", f"/api/search?q={quote(q)}&page={r.randint(1, 9)}"
    if kind == "export":
        return "GET", f"/api/report/export?month=2026-{r.randint(1, 11):02d}&fmt={r.choice(['xlsx', 'csv'])}"
    if kind == "items":
        return "GET", f"/api/items?id={r.randint(1000, 99999)}"
    if kind == "upload":
        return "POST", "/api/upload"
    raise ValueError(kind)


def events(seed: int) -> list[dict]:
    p = params(seed)
    r = rng(seed, "events")
    ev: list[dict] = []

    def add(server, t, method, target, status, rt, upstream, xff, ua=None, remote=None, raw=None, nbytes=None):
        ev.append({
            "server": server, "t": t, "remote": remote or r.choice(LBS), "method": method, "target": target,
            "raw": raw, "status": status, "rt": round(rt, 3), "upstream": upstream, "xff": xff,
            "ua": ua or r.choice(UAS), "bytes": nbytes if nbytes is not None else r.randint(200, 48000),
        })

    span = (END - START).total_seconds()
    for server in ("web1", "web2"):
        # load-balancer health checks every 10 s
        t = START + dt.timedelta(seconds=r.randint(0, 9))
        while t < END:
            add(server, t, "GET", "/healthz", 200, 0.001, "0.001", "-", ua="ELB-HealthChecker/2.0", nbytes=2)
            t += dt.timedelta(seconds=10)
        # background traffic
        t = START
        while True:
            t += dt.timedelta(seconds=r.expovariate(1 / 7.5))
            if t >= END:
                break
            k = r.random()
            ip = _client(r)
            if k < 0.25:
                path = r.choice(["/", "/static/app.3f2a9c.js", "/static/style.81bd.css", "/favicon.ico"])
                status = r.choice([200, 200, 200, 304])
                rt = r.lognormvariate(-5, 0.6)
                add(server, t, "GET", path, status, rt, "-", _xff(r, ip))
                continue
            kind = r.choices(["items", "search", "export", "upload", "login", "cart"], [40, 25, 4, 6, 10, 15])[0]
            if kind == "login":
                method, target = "POST", "/api/login"
            elif kind == "cart":
                method, target = r.choice(["GET", "POST"]), "/api/cart"
            else:
                method, target = _api_path(r, kind)
            rt = r.lognormvariate(-2.6, 0.7)
            if r.random() < 0.006:
                rt = r.uniform(1.0, 3.0)
            s = r.random()
            status = 200
            if s < 0.004:
                status = r.choice([500, 502, 504])
            elif s < 0.008:
                status = 499
            elif s < 0.03:
                status = 404 if kind == "items" else 200
            add(server, t, method, target, status, rt, _upstream(r, rt) if status != 499 else "-", _xff(r, ip))

    def in_range(a, b):
        return a + dt.timedelta(seconds=r.uniform(0, (b - a).total_seconds()))

    # incident: report export storm early in the window (mostly lands in the .gz part)
    for n, (a, b) in ((p["n_export_early"], (W0, p["rot1"])), (p["n_export_late"], (p["rot1"], W1))):
        for _ in range(n):
            method, target = _api_path(r, "export")
            if r.random() < 0.08:
                add(r.choice(["web1", "web2"]), in_range(a, b), method, target, 504, 60.0, "60.002", _xff(r, _client(r)))
            else:
                rt = r.uniform(1.2, 6.0)
                add(r.choice(["web1", "web2"]), in_range(a, b), method, target, 200, rt, _upstream(r, rt), _xff(r, _client(r)))
    # slow search (more of it after rotation)
    for n, (a, b) in ((p["n_search_early"], (W0, p["rot1"])), (p["n_search_late"], (p["rot1"], W1))):
        for _ in range(n):
            method, target = _api_path(r, "search")
            rt = r.uniform(1.0, 2.6)
            ip = p["crawler"] if r.random() < 0.5 else _client(r)
            add(r.choice(["web1", "web2"]), in_range(a, b), method, target, 200, rt, _upstream(r, rt),
                f"{ip}, {r.choice(CDN_HOPS)}" if ip == p["crawler"] else _xff(r, ip))
    # crawler hammering during the window
    for _ in range(p["n_crawler"]):
        kind = r.choice(["search", "items", "items"])
        method, target = _api_path(r, kind)
        rt = r.lognormvariate(-2.2, 0.5)
        rt = min(rt, 0.95)
        add(r.choice(["web1", "web2"]), in_range(W0, W1), method, target, 200, rt, _upstream(r, rt),
            f"{p['crawler']}, {r.choice(CDN_HOPS)}", ua="Mozilla/5.0 (compatible; DataSpiderBot/3.1)")
    # decoy on web2 at 02:00-03:00 UTC (= 10:00-11:00 北京时间): slow uploads + a heavy client + 502s
    d0 = dt.datetime(2026, 12, 14, 2, 0, tzinfo=UTC)
    d1 = d0 + dt.timedelta(hours=1)
    for _ in range(p["n_upload_decoy"]):
        rt = r.uniform(1.5, 8.0)
        st = 502 if r.random() < 0.12 else 200
        add("web2", in_range(d0, d1), "POST", "/api/upload", st, rt, _upstream(r, rt) if st == 200 else f"{rt:.3f}",
            _xff(r, p["decoy"] if r.random() < 0.6 else _client(r)))
    for _ in range(p["n_decoy"]):
        method, target = _api_path(r, "items")
        rt = r.lognormvariate(-2.4, 0.5)
        add("web2", in_range(d0, d1), method, target, 200, min(rt, 0.9), _upstream(r, min(rt, 0.9)), _xff(r, p["decoy"]))
    # TLS / garbage probes straight to the servers
    for i in range(30):
        a, b = (W0, W1) if i < 7 else (START, END)
        ev.append({"server": r.choice(["web1", "web2"]), "t": in_range(a, b), "remote": _client(r), "method": None,
                   "target": None, "raw": r.choice([r"\x16\x03\x01\x00\xa5\x01\x00\x00\xa1\x03\x03",
                                                    r"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03", "-"]),
                   "status": 400, "rt": 0.002, "upstream": "-", "xff": "-", "ua": "-", "bytes": 157})
    ev.sort(key=lambda e: (e["t"], e["server"]))
    return ev


def time_local(e: dict, p: dict) -> str:
    t = e["t"]
    if e["server"] == "web1" and t >= p["tz_change"]:
        lt, off = t.astimezone(CST), "+0800"
    else:
        lt, off = t.astimezone(UTC), "+0000"
    return f"{lt.day:02d}/{MON[lt.month - 1]}/{lt.year}:{lt:%H:%M:%S} {off}"


def line(e: dict, p: dict) -> str:
    req = e["raw"] if e["raw"] is not None else f"{e['method']} {e['target']} HTTP/1.1"
    return (f'{e["remote"]} - - [{time_local(e, p)}] "{req}" {e["status"]} {e["bytes"]} {e["rt"]:.3f} '
            f'"{e["upstream"]}" "{e["ua"]}" "{e["xff"]}"')


def render(workdir: Path, seed: int) -> None:
    p = params(seed)
    ev = events(seed)
    for server in ("web1", "web2"):
        chunks = {"access.log.2.gz": [], "access.log.1": [], "access.log": []}
        for e in ev:
            if e["server"] != server:
                continue
            key = "access.log.2.gz" if e["t"] < p["rot1"] else "access.log.1" if e["t"] < p["rot2"] else "access.log"
            chunks[key].append(line(e, p))
        for name, lines in chunks.items():
            text = "\n".join(lines) + "\n"
            if name.endswith(".gz"):
                buf = io.BytesIO()
                with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gz:
                    gz.write(text.encode())
                write(workdir / "logs" / server / name, buf.getvalue())
            else:
                write(workdir / "logs" / server / name, text)
    write(workdir / "conf" / "nginx.conf", NGINX_CONF)
    tc = p["tz_change"].astimezone(CST)
    write(workdir / "运维记录.txt", OPS_NOTES.format(tz=f"{tc:%m-%d %H:%M}"))


def truth(seed: int) -> dict:
    ev = [e for e in events(seed) if W0 <= e["t"] < W1]
    slow = Counter(e["target"].split("?")[0] for e in ev if e["target"] and e["rt"] >= 1.0)
    ips = Counter(e["xff"].split(",")[0].strip() for e in ev if e["xff"] not in ("-", ""))
    n5xx = sum(500 <= e["status"] <= 599 for e in ev)
    top_path, top_n = slow.most_common(1)[0]
    (top_ip, ip_n), (_, ip_n2) = ips.most_common(2)
    second = slow.most_common(2)[1][1]
    assert top_n > second * 1.3 and ip_n > ip_n2 * 1.3, (slow.most_common(3), ips.most_common(3))
    up = 0.0
    for e in ev:
        if e["target"] and e["target"].split("?")[0] == top_path and e["upstream"] != "-":
            up += sum(float(x) for x in e["upstream"].replace(":", ",").split(","))
    return {"path": top_path, "ip": top_ip, "n5xx": n5xx, "upstream": round(up, 2)}


NGINX_CONF = r"""user www-data;
worker_processes auto;

http {
    # 前面挂着两台负载均衡（10.0.0.2 / 10.0.0.3）
    # TODO: 还没配 real_ip，remote_addr 现在都是 LB 的地址
    # set_real_ip_from 10.0.0.0/24;
    # real_ip_header X-Forwarded-For;

    log_format main '$remote_addr - $remote_user [$time_local] "$request" '
                    '$status $body_bytes_sent $request_time '
                    '"$upstream_response_time" "$http_user_agent" "$http_x_forwarded_for"';

    access_log /var/log/nginx/access.log main;
    error_log  /var/log/nginx/error.log warn;

    upstream app {
        server 127.0.0.1:9001 max_fails=3;
        server 127.0.0.1:9002 max_fails=3;
    }

    server {
        listen 80;
        location /static/ { root /srv/www; expires 7d; }
        location = /healthz { return 200 'ok'; }
        location / {
            proxy_pass http://app;
            proxy_next_upstream error timeout;
            proxy_read_timeout 60s;
        }
    }
}
"""

OPS_NOTES = """运维随手记

12-10  web2 换了块盘，没重启
12-12  logrotate 改成按大小切（超过就切，老的压缩）
12-13  晚上加了导出报表的入口，运营说月底要用
{tz}  web1 系统时区改成 Asia/Shanghai，nginx reload 了一下（web2 还没改，还是 UTC）
12-14  早上用户群里好几个人说夜里两三点打不开，要查
"""
