"""Isolated local controllers. Only proxy definitions, DNS and hosts are used."""

from __future__ import annotations

import copy
import http.client
import json
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlencode

from .profile import HIDE, KEY, Problem, address

URL = "https://www.gstatic.com/generate_204"


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def normalize_dns(entry):
    s = str(entry).strip().lower()
    s = re.sub(r"^(?:udp|tcp)://", "", s)
    s = re.sub(r":53$", "", s)
    return s


def config(profile, indices, alternative, interface, ctrl, secret, dns_port):
    dns = copy.deepcopy(profile.doc.get("dns", {}))
    if not dns.get("enable"):
        raise Problem("此订阅没有启用内置 DNS，无法进行单变量对照。")
    original = dns.pop("listen", "")
    # Move a self-referencing resolver together with its listener, never use the user's service.
    if original:
        old = str(original).rsplit(":", 1)[-1]
        dns["listen"] = f"127.0.0.1:{dns_port}"
        for field in [
            KEY,
            "nameserver",
            "fallback",
            "default-nameserver",
            "direct-nameserver",
        ]:
            if field not in dns:
                continue
            if not isinstance(dns[field], list):
                raise Problem("不支持这种 DNS 格式。")
            dns[field] = [
                re.sub(
                    r"^(udp://|tcp://)?127\.0\.0\.1:" + re.escape(old) + r"$",
                    lambda m: (m[1] or "") + dns["listen"],
                    str(v),
                )
                for v in dns[field]
            ]
    if alternative:
        dns[KEY] = [address(alternative)]
    if dns.get("proxy-server-nameserver-policy"):
        raise Problem("原订阅有节点域名专用策略，无法只改通用 DNS 做可靠比较。")
    nodes = []
    for i in indices:
        n = profile.nodes[i].copy()
        if n.get("dialer-proxy") or n.get("interface-name"):
            raise Problem("所选节点绑定了上游代理或专用网卡，不能独立还原。")
        if n.get("type") not in {
            "ss",
            "ssr",
            "vmess",
            "vless",
            "trojan",
            "hysteria",
            "hysteria2",
            "tuic",
            "anytls",
            "socks5",
            "http",
        }:
            raise Problem("遇到暂不支持的节点协议。")
        if n.get("plugin") not in (None, "", "obfs", "v2ray-plugin", "shadow-tls"):
            raise Problem("不支持外部插件。")
        n["name"] = f"N{i}"
        nodes.append(n)
    cfg = {
        "interface-name": interface,
        "external-controller": f"127.0.0.1:{ctrl}",
        "secret": secret,
        "log-level": "debug",
        "mode": "rule",
        "ipv6": bool(profile.doc.get("ipv6", False)),
        "hosts": profile.doc.get("hosts", {}),
        "dns": dns,
        "proxies": nodes,
        "rules": ["MATCH,REJECT"],
    }
    return cfg


class Client:
    def __init__(self, port, token):
        self.port = port
        self.token = token
        self.ips = {}

    def request(self, path, timeout):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request("GET", path, headers={"Authorization": "Bearer " + self.token})
            r = c.getresponse()
            return json.loads(r.read(8192))
        finally:
            c.close()

    def logs(self, stream):
        for line in stream:
            m = re.search(
                r"\[DNS\] (\S+) --> \[([0-9a-fA-F:. ]+)\]", line.decode(errors="ignore")
            )
            if m:
                self.ips[m[1].lower()] = m[2].split()

    def delay(self, i):
        try:
            d = self.request(
                f"/proxies/N{i}/delay?"
                + urlencode({"url": URL, "timeout": 6000, "expected": "204"}),
                8,
            )
            return int(d.get("delay", 0)) or None
        except (OSError, ValueError, http.client.HTTPException):
            return None


@contextmanager
def instance(profile, indices, alt, interface, exe, cancel):
    c = Client(port(), secrets.token_hex(24))
    cfg = config(profile, indices, alt, interface, c.port, c.token, port())
    with tempfile.TemporaryDirectory(prefix="cm-test-") as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf8")
        proc = subprocess.Popen(
            [str(exe), "-d", tmp],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=HIDE,
        )
        try:
            t = threading.Thread(target=c.logs, args=(proc.stdout,), daemon=True)
            t.start()
            end = time.monotonic() + 12
            while not cancel.is_set():
                if proc.poll() is not None or time.monotonic() > end:
                    raise Problem(
                        "临时内核未能启动。请检查内核路径、网卡名称和订阅格式。"
                    )
                try:
                    if c.request("/version", 0.5).get("version"):
                        break
                except (OSError, ValueError, http.client.HTTPException):
                    pass
                cancel.wait(0.12)
            if cancel.is_set():
                raise Problem("已取消。")
            path.unlink(missing_ok=True)
            yield c
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdout.close()


@dataclass
class Row:
    number: int
    entry: int
    protocol: str
    before: list
    after: list
    old_ips: list
    new_ips: list

    @property
    def verdict(self):
        if not any(self.before) and all(self.after):
            return "恢复"
        if any(self.before) and not all(self.after):
            return "有回退风险"
        if all(self.before) and all(self.after):
            return "均通过"
        if not any(self.before + self.after):
            return "均失败"
        return "波动"


def summary(rows):
    return (
        sum(all(r.before) for r in rows),
        sum(all(r.after) for r in rows),
        sum(r.verdict == "恢复" for r in rows),
        sum(r.verdict == "有回退风险" for r in rows),
    )


def flaky_count(rows):
    return sum(r.verdict == "波动" for r in rows)


def advised(rows):
    a, b, recovered, risk = summary(rows)
    flaky = flaky_count(rows)
    if not rows or risk or not recovered or b <= a:
        return False
    # Zero regression tolerance; allow minor isolated flakiness (<=10%) only on larger positive batches.
    return flaky == 0 or (recovered >= 3 and flaky * 10 <= len(rows))


def report(rows, server):
    a, b, recovered, risk = summary(rows)
    data = {
        "scope": "isolated mihomo, two trials per DNS; no device verification",
        "target": URL,
        "candidate": server,
        "summary": {
            "total": len(rows),
            "before_passed": a,
            "after_passed": b,
            "recovered": recovered,
            "risk": risk,
            "flaky": flaky_count(rows),
        },
        "suggest_copy": advised(rows),
        "results": [],
    }
    for r in rows:
        item = asdict(r)
        item["verdict"] = r.verdict
        for k in ("old_ips", "new_ips"):
            item[k] = len(item[k])
        data["results"].append(item)
    return json.dumps(data, ensure_ascii=False, indent=2)


def compare(profile, indices, server, interface, exe, progress, cancel, workers=18):
    ip = address(server)
    existing = profile.doc.get("dns", {}).get(KEY) or []
    if len(existing) == 1 and normalize_dns(existing[0]) == ip:
        raise Problem("修复 DNS 与原配置相同，请换一个地址再试。")
    if not Path(exe).is_file():
        raise Problem("未找到可用的 Mihomo 内核，请在“高级设置”中选择内核文件。")
    if not indices:
        raise Problem("没有可测试节点。")
    rows = {
        i: Row(
            i + 1,
            profile.groups.index(str(profile.nodes[i]["server"])) + 1,
            profile.nodes[i]["type"],
            [],
            [],
            [],
            [],
        )
        for i in indices
    }
    if workers not in (6, 18):
        raise Problem("并发数仅支持 6 或 18。")
    total = len(indices) * 4
    done = 0
    for phase, alt in enumerate((False, True, True, False), 1):
        name = "修复 DNS" if alt else "原配置"
        progress(done, total, f"第 {phase}/4 轮 · 测试{name} · 正在启动独立内核…")
        with instance(
            profile, indices, ip if alt else "", interface, exe, cancel
        ) as c:
            with ThreadPoolExecutor(max_workers=min(len(indices), workers)) as pool:

                def probe(i):
                    if not cancel.is_set():
                        return c.delay(i)

                futures = {pool.submit(probe, i): i for i in indices}
                for future in as_completed(futures):
                    i = futures[future]
                    ms = future.result()
                    if cancel.is_set():
                        raise Problem("已取消，未生成修复建议。")
                    r = rows[i]
                    (r.after if alt else r.before).append(ms)
                    done += 1
                    progress(
                        done,
                        total,
                        f"第 {phase}/4 轮 · 测试{name} · 已完成 {done}/{total}",
                    )
            for i in indices:
                r = rows[i]
                ips = r.new_ips if alt else r.old_ips
                for addr in c.ips.get(str(profile.nodes[i]["server"]).lower(), []):
                    if addr not in ips:
                        ips.append(addr)
    return list(rows.values())
