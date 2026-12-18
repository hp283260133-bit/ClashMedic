import json
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from clashmedic import engine, profile
from clashmedic.engine import Row, advised, compare, config, normalize_dns, report
from clashmedic.profile import (
    KEY,
    MAX_NODES,
    Problem,
    Profile,
    address,
    parse,
    save_copy,
)
from clashmedic.repair import install, restore

DNS = "223.5.5.5"


@pytest.fixture
def demo(tmp_path):
    root = tmp_path / "profiles"
    root.mkdir()
    p = root / "demo.yaml"
    p.write_bytes(Path("examples/demo.yaml").read_bytes())
    (tmp_path / "profiles.yaml").write_text(
        "items:\n- {type: remote, file: demo.yaml, option: {script: test1}}\n",
        encoding="utf8",
    )
    (root / "test1.js").write_bytes(
        b"function main(config, profileName) {return config;}"
    )
    return Profile.open(p)


def test_scope(demo):
    assert len(demo.nodes) == 2 and demo.targets() == [0, 1]
    assert not demo.truncated
    assert demo.targets(limit=1) == [0]
    a, b = [config(demo, [0], ip, "WLAN", 22000, "test", 22001) for ip in ["", DNS]]
    assert a["dns"][KEY] == ["udp://127.0.0.1:22001"]
    assert a["hosts"] == demo.doc["hosts"]
    assert b["dns"][KEY] == [DNS]
    a["dns"][KEY] = [DNS]
    assert a == b and a["rules"] == ["MATCH,REJECT"]
    assert "tun" not in a and a["external-controller"] == "127.0.0.1:22000"


def test_dns_self_ref_all_fields(demo):
    demo.doc["dns"]["default-nameserver"] = ["127.0.0.1:7874"]
    demo.doc["dns"]["direct-nameserver"] = ["tcp://127.0.0.1:7874"]
    cfg = config(demo, [0], "", "WLAN", 22000, "test", 22001)
    assert cfg["dns"]["default-nameserver"] == ["127.0.0.1:22001"]
    assert cfg["dns"]["direct-nameserver"] == ["tcp://127.0.0.1:22001"]


def test_normalize_and_same_dns(demo):
    assert normalize_dns("udp://223.5.5.5:53") == "223.5.5.5"
    assert normalize_dns("tcp://223.5.5.5:53") == "223.5.5.5"
    demo.doc["dns"][KEY] = ["udp://223.5.5.5:53"]
    with pytest.raises(Problem, match="相同"):
        compare(demo, [0], DNS, "WLAN", __file__, lambda *a: None, threading.Event())


def test_export(demo, tmp_path):
    out = save_copy(demo, tmp_path / "out.yaml", DNS)
    expected = parse(demo.raw)
    expected["dns"][KEY] = [DNS]
    assert parse(out.read_bytes()) == expected
    assert demo.path.read_bytes() == demo.raw
    with pytest.raises(FileExistsError):
        save_copy(demo, out, DNS)
    with pytest.raises(Problem):
        save_copy(demo, demo.path, DNS)
    js = demo.patched(DNS, True)
    assert DNS.encode() in js and b"fixture" not in js
    demo.path.write_bytes(b"new")
    with pytest.raises(Problem):
        demo.patched(DNS)


def test_restore(demo):
    js = demo.path.with_name("test1.js")
    before = js.read_bytes()
    install(demo, DNS)
    assert js.read_bytes() != before
    restore(demo)
    assert js.read_bytes() == before
    install(demo, DNS)
    js.write_bytes(b"other changes")
    with pytest.raises(Problem):
        restore(demo)
    assert js.read_bytes() == b"other changes"


def test_existing(demo):
    js = demo.path.with_name("test1.js")
    js.write_bytes(b"custom")
    with pytest.raises(Problem):
        install(demo, DNS)
    assert js.read_bytes() == b"custom"


def test_shared(demo, tmp_path):
    with (tmp_path / "profiles.yaml").open("a") as f:
        f.write("- {type: remote, file: other.yaml, option: {script: test1}}\n")
    with pytest.raises(Problem, match="共用"):
        install(demo, DNS)


@pytest.mark.parametrize(
    "x",
    [
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
        "10.1.2.3",
        "1.1.1.1#WLAN",
        '8.8.8.8";x',
        "::1",
    ],
)
def test_address(x):
    with pytest.raises(Problem):
        address(x)


def test_advice():
    good = Row(1, 1, "trojan", [None, None], [2, 1], ["10.0.0.1"], ["1.2.3.4"])
    assert advised([good])
    # Any regression risk always blocks advice
    for old, new in [
        ([5, 2], [1, None]),
        ([3, 2], [None, None]),
    ]:
        bad = Row(2, 1, "ss", old, new, [], [])
        assert not advised([good, bad])
    # Flaky on tiny batch (1/2 = 50%) blocks advice
    flaky = Row(2, 1, "ss", [None, None], [3, None], [], [])
    assert not advised([good, flaky])
    # Minor isolated flakiness (1/10 = 10%, 9 recovered, 0 risk) is allowed
    batch = [
        Row(i, 1, "trojan", [None, None], [50, 60], [], []) for i in range(1, 10)
    ] + [Row(10, 1, "trojan", [None, None], [50, None], [], [])]
    assert advised(batch)
    s = report([good], DNS)
    parsed = json.loads(s)
    assert "10.0.0.1" not in s and "1.2.3.4" not in s and parsed["suggest_copy"]
    assert parsed["summary"]["recovered"] == 1


def test_four_phases(demo, monkeypatch):
    seq = []

    @contextmanager
    def fake(p, indices, alt, *args):
        seq.append(alt)
        yield SimpleNamespace(ips={}, delay=lambda i: 42 if alt else None)

    monkeypatch.setattr(engine, "instance", fake)
    r = compare(demo, [0, 1], DNS, "WLAN", __file__, lambda *a: None, threading.Event())
    assert seq == ["", DNS, DNS, ""] and advised(r)
    stop = threading.Event()
    stop.set()
    with pytest.raises(Problem, match="取消"):
        compare(demo, [0], DNS, "WLAN", __file__, lambda *a: None, stop)


def test_list_interfaces_filters_virtual(monkeypatch):
    monkeypatch.setattr(profile.os, "name", "nt")
    monkeypatch.setattr(
        profile,
        "_windows_adapters",
        lambda: [
            ("Meta", "Meta Tunnel", 53, 1),
            ("本地连接", "Wintun Userspace Tunnel", 53, 2),
            ("本地连接* 1", "Microsoft Wi-Fi Direct Virtual Adapter", 71, 2),
            ("WLAN", "Intel(R) Wireless-AC 9560 160MHz", 71, 1),
            ("以太网 2", "Realtek PCIe GbE Family Controller", 6, 2),
            ("蓝牙网络连接", "Bluetooth Device (Personal Area Network)", 6, 2),
            ("Loopback Pseudo-Interface 1", "Software Loopback", 24, 1),
        ],
    )
    nics = profile.list_interfaces()
    assert nics[:2] == ["WLAN", "以太网 2"]
    assert all(x not in nics for x in ("Meta", "本地连接", "本地连接* 1", "蓝牙网络连接"))


def test_invalid():
    with pytest.raises(Problem):
        parse(b"password: [not-a-yaml")
    with pytest.raises(Problem):
        parse(b"dns: {}\ndns: {}")


@pytest.mark.parametrize("workers", [6, 18])
def test_speed_progress_and_order(demo, monkeypatch, workers):
    traces = []

    @contextmanager
    def fake(p, indices, alt, *args):
        yield SimpleNamespace(ips={}, delay=lambda i: 100 + i if alt else 20 + i)

    monkeypatch.setattr(engine, "instance", fake)
    r = compare(
        demo,
        [1, 0],
        DNS,
        "WLAN",
        __file__,
        lambda a, b, s: traces.append((a, b)),
        threading.Event(),
        workers,
    )
    assert [n.number for n in r] == [2, 1]
    assert r[0].before == [21, 21] and r[1].after == [100, 100]
    assert traces[-1] == (8, 8)
    assert sorted(set(traces)) == [(i, 8) for i in range(9)]


def test_invalid_speed(demo):
    with pytest.raises(Problem, match="并发"):
        compare(
            demo, [0], DNS, "WLAN", __file__, lambda *a: None, threading.Event(), 999
        )


def test_truncated_cap(demo):
    demo.nodes = demo.nodes * (MAX_NODES + 5)
    assert demo.truncated
    assert len(demo.targets()) == MAX_NODES
