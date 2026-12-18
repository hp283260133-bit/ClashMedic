from __future__ import annotations

import ctypes
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from io import StringIO
from pathlib import Path

from ruamel.yaml import YAML

KEY = "proxy-server-nameserver"
MAX_NODES = 120
HIDE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
META = re.compile(
    r"^(?:traffic\s*:|expire|剩余流量|套餐到期|距离下次|最新官网|发送邮件|导航页|重置时间|流量剩余)",
    re.I,
)
VIRTUAL_NIC = re.compile(
    r"(?:meta|clash|mihomo|wintun|utun|tun\d*|tap|tailscale|zerotier|wireguard|vethernet|loopback|vmware|virtualbox|virtual|wi-fi direct|bluetooth|radmin|sing-box|nekobox|hyper-v|vpn)",
    re.I,
)


class Problem(Exception):
    pass


def parse(raw):
    try:
        if len(raw) > 8_000_000:
            raise Problem("配置超过 8 MB，请选择较小的本地订阅。")
        doc = YAML(typ="safe").load(raw)
        if not isinstance(doc, dict):
            raise ValueError
        return doc
    except Problem:
        raise
    except Exception:
        raise Problem("无法读取 YAML，请检查格式、重复键和文件编码。") from None


def address(value):
    try:
        ip = ipaddress.ip_address(value.strip())
        if ip.version == 4 and ip.is_global and not ip.is_multicast:
            return str(ip)
    except ValueError:
        pass
    raise Problem("请填写可信的公共 IPv4 DNS 地址（如 223.5.5.5）。")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def real_nodes(doc):
    items = doc.get("proxies")
    if not isinstance(items, list):
        raise Problem("需要含 proxies 列表的本地 YAML，暂不展开远程 provider。")
    result = []
    for n in items:
        if not isinstance(n, dict) or not isinstance(n.get("name"), str):
            continue
        name = re.sub(r"^[^a-zA-Z0-9\u4e00-\u9fff]+", "", n["name"])
        if META.search(name) or not n.get("server") or not n.get("port"):
            continue
        result.append(n)
    if not result:
        raise Problem("没有找到带入口和端口的代理节点。")
    return result


@dataclass
class Profile:
    path: Path
    raw: bytes
    doc: dict
    nodes: list
    groups: list

    @classmethod
    def open(cls, path):
        p = Path(path).resolve()
        raw = p.read_bytes()
        doc = parse(raw)
        dns = doc.get("dns", {})
        if not isinstance(dns, dict):
            raise Problem("DNS 段格式无效。")
        nodes = real_nodes(doc)
        groups = list(dict.fromkeys(str(n["server"]) for n in nodes))
        return cls(p, raw, doc, nodes, groups)

    @property
    def hint(self):
        dns = self.doc.get("dns", {})
        servers = dns.get(KEY) or []
        if not dns.get("enable"):
            return "该订阅未启用内置 DNS，暂不支持自动诊断"
        if any("127.0.0.1" in str(v) or "localhost" in str(v) for v in servers):
            return "检测到节点 DNS 指向本机回环，建议立即诊断"
        if not servers:
            return "该订阅未单独指定节点 DNS，可对比测试"
        return "该订阅已配置独立节点 DNS，可对比测试"

    def targets(self, limit=MAX_NODES):
        return list(range(min(len(self.nodes), limit)))

    @property
    def truncated(self):
        return len(self.nodes) > MAX_NODES

    def patched(self, server, script=False):
        ip = address(server)
        if not self.doc.get("dns", {}).get("enable"):
            raise Problem("当前配置没有启用 DNS。")
        if self.path.read_bytes() != self.raw:
            raise Problem("源文件已更改，请重新载入并复测。")
        if script:
            return (
                '// ClashMedic | install on this profile only\nfunction main(config, profileName) {\n  if (config.dns && config.dns.enable) config.dns["proxy-server-nameserver"] = '
                + json.dumps([ip])
                + ";\n  return config;\n}\n"
            ).encode()
        try:
            y = YAML()
            y.preserve_quotes = True
            y.width = 4096
            d = y.load(self.raw.decode("utf-8-sig"))
            d["dns"][KEY] = [ip]
            out = StringIO()
            y.dump(d, out)
            raw = out.getvalue().encode()
            expect = parse(self.raw)
            expect["dns"][KEY] = [ip]
            if parse(raw) != expect:
                raise ValueError
            return raw
        except Exception:
            raise Problem("写入会改变其他配置项，已取消。") from None


def save_copy(profile, target, server, script=False):
    dst = Path(target)
    if dst.is_symlink() or dst.resolve() == profile.path:
        raise Problem("请另选新文件，不能覆盖源订阅或符号链接。")
    if dst.suffix.lower() not in ((".js",) if script else (".yml", ".yaml")):
        raise Problem("文件扩展名不正确。")
    data = profile.patched(server, script)
    # Never overwrite an unrelated file, even on a race.
    with dst.open("xb") as f:
        f.write(data)
    return dst


def _verge_dir():
    base = Path(os.environ.get("APPDATA", ""))
    for folder in (
        "io.github.clash-verge-rev.clash-verge-rev",
        "clash-verge",
    ):
        cand = base / folder
        if (cand / "profiles.yaml").is_file():
            return cand
    return base / "io.github.clash-verge-rev.clash-verge-rev"


def profiles():
    v = _verge_dir()
    try:
        records = parse((v / "profiles.yaml").read_bytes())["items"]
    except Exception:
        return []
    result = []
    for item in records:
        if not isinstance(item, dict) or item.get("type") not in ("remote", "local"):
            continue
        path = (v / "profiles" / str(item.get("file", ""))).resolve()
        if path.parent == (v / "profiles").resolve() and path.is_file():
            result.append((str(item.get("name") or path.stem), path))
    return result


def detect_proxy_port(default=7897):
    v = _verge_dir()
    for fname, keys in (
        ("verge.yaml", ("verge_mixed_port",)),
        ("clash-verge.yaml", ("mixed-port", "port")),
        ("config.yaml", ("mixed-port", "port")),
    ):
        p = v / fname
        if not p.is_file():
            continue
        try:
            doc = parse(p.read_bytes())
        except Exception:
            continue
        for k in keys:
            val = doc.get(k)
            if isinstance(val, int) and 1 <= val <= 65535:
                return val
    return default


def _windows_adapters():
    from ctypes import wintypes

    class AdapterAddresses(ctypes.Structure):
        pass

    AdapterAddresses._fields_ = [
        ("Length", wintypes.ULONG),
        ("IfIndex", wintypes.DWORD),
        ("Next", ctypes.POINTER(AdapterAddresses)),
        ("AdapterName", ctypes.c_char_p),
        ("FirstUnicastAddress", ctypes.c_void_p),
        ("FirstAnycastAddress", ctypes.c_void_p),
        ("FirstMulticastAddress", ctypes.c_void_p),
        ("FirstDnsServerAddress", ctypes.c_void_p),
        ("DnsSuffix", wintypes.LPWSTR),
        ("Description", wintypes.LPWSTR),
        ("FriendlyName", wintypes.LPWSTR),
        ("PhysicalAddress", ctypes.c_ubyte * 8),
        ("PhysicalAddressLength", wintypes.DWORD),
        ("Flags", wintypes.DWORD),
        ("Mtu", wintypes.DWORD),
        ("IfType", wintypes.DWORD),
        ("OperStatus", wintypes.DWORD),
    ]

    iphlpapi = ctypes.WinDLL("iphlpapi")
    size = wintypes.ULONG(0)
    # AF_UNSPEC=0, GAA_FLAG_SKIP_UNICAST|ANYCAST|MULTICAST|DNS_SERVER = 0x000F
    iphlpapi.GetAdaptersAddresses(0, 0x000F, None, None, ctypes.byref(size))
    if not size.value:
        return []
    buf = ctypes.create_string_buffer(size.value)
    if iphlpapi.GetAdaptersAddresses(0, 0x000F, None, buf, ctypes.byref(size)) != 0:
        return []
    items = []
    cur = ctypes.cast(buf, ctypes.POINTER(AdapterAddresses))
    while cur:
        a = cur.contents
        items.append((a.FriendlyName or "", a.Description or "", a.IfType, a.OperStatus))
        cur = a.Next
    return items


def list_interfaces():
    connected = []
    others = []
    if os.name == "nt":
        try:
            for name, desc, if_type, oper_status in _windows_adapters():
                if not name or if_type not in (6, 71):
                    continue
                if VIRTUAL_NIC.search(name) or VIRTUAL_NIC.search(desc):
                    continue
                if oper_status == 1:
                    connected.append(name)
                else:
                    others.append(name)
        except OSError:
            pass
    ordered = list(dict.fromkeys(connected + others))
    for fallback in ("WLAN", "Wi-Fi", "以太网", "Ethernet"):
        if fallback not in ordered:
            ordered.append(fallback)
    return ordered


def find_core():
    bases = (
        os.environ.get("ProgramFiles", ""),
        os.environ.get("LOCALAPPDATA", ""),
    )
    paths = []
    for x in bases:
        if not x:
            continue
        root = Path(x)
        paths.extend(
            [
                root / "Clash Verge" / "verge-mihomo.exe",
                root / "Clash Verge" / "verge-mihomo-alpha.exe",
                root / "Mihomo Party" / "resources" / "sidecar" / "mihomo.exe",
                root / "Clash Party" / "resources" / "sidecar" / "mihomo.exe",
            ]
        )
    for name in ("mihomo", "verge-mihomo"):
        if x := shutil.which(name):
            paths.append(Path(x))
    if os.name == "nt":
        import winreg

        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(
                    root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
                ) as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        name = winreg.EnumKey(key, i)
                        low = name.lower()
                        if "clash" not in low and "mihomo" not in low:
                            continue
                        with winreg.OpenKey(key, name) as app:
                            loc = Path(winreg.QueryValueEx(app, "InstallLocation")[0])
                            paths.extend(
                                [
                                    loc / "verge-mihomo.exe",
                                    loc / "resources" / "sidecar" / "mihomo.exe",
                                ]
                            )
            except OSError:
                pass
    return next((str(p.resolve()) for p in paths if p.is_file()), "")
