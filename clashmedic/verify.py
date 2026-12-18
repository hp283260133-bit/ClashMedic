"""Explicit, read-only check through the proxy the user chooses."""

import http.client
import time
from concurrent.futures import ThreadPoolExecutor

TARGETS = [
    ("www.gstatic.com", "/generate_204", "Google 连通检测"),
    ("www.google.com", "/", "Google 搜索"),
    ("mail.google.com", "/mail/", "Gmail"),
    ("gemini.google.com", "/app", "Gemini"),
    ("chatgpt.com", "/robots.txt", "ChatGPT"),
]


def check_current(port):
    def visit(item):
        name, path, label = item
        start = time.monotonic()
        c = http.client.HTTPSConnection("127.0.0.1", port, timeout=7)
        try:
            c.set_tunnel(name, 443)
            c.request("GET", path)
            r = c.getresponse()
            r.read(512)
            ms = round(1000 * (time.monotonic() - start))
            msg = f"HTTP {r.status}" + ("（跳转）" if 300 <= r.status < 400 else "")
            return True, f"✓ {label} ({name})   {msg}   {ms} ms"
        except (OSError, http.client.HTTPException) as e:
            return False, f"✗ {label} ({name})   连接失败（{type(e).__name__}）"
        finally:
            c.close()

    with ThreadPoolExecutor(len(TARGETS)) as pool:
        results = list(pool.map(visit, TARGETS))
    passed = sum(ok for ok, _ in results)
    lines = [line for _, line in results]
    summary = (
        f"当前代理连通正常（{passed}/{len(TARGETS)} 个站点可达）"
        if passed == len(TARGETS)
        else f"部分或全部站点不可达（{passed}/{len(TARGETS)} 个站点可达）"
    )
    return (
        f"本机代理端口 127.0.0.1:{port}\n"
        f"{summary}\n\n"
        + "\n".join(lines)
        + "\n\n说明：仅检测当前运行的代理端口，不会切换订阅；网页响应不代表账号登录或地区权限正常。"
    )
