"""Guarded changes to a unique, unmodified Clash Verge profile script."""

import os
import re
import tempfile
from pathlib import Path

from .profile import Problem, digest, parse


def script_path(profile):
    v = profile.path.parent.parent
    if profile.path.parent.name != "profiles":
        raise Problem("仅支持 Clash Verge 的订阅专属脚本。")
    items = parse((v / "profiles.yaml").read_bytes())["items"]
    keys = [
        (r.get("option") or {}).get("script")
        for r in items
        if r.get("file") == profile.path.name and r.get("type") in ("local", "remote")
    ]
    if len(keys) != 1 or not re.fullmatch(r"[\w-]+", str(keys[0] or "")):
        raise Problem("未找到专属脚本，请导出副本。")
    key = keys[0]
    if sum((r.get("option") or {}).get("script") == key for r in items) != 1:
        raise Problem("脚本被多个订阅共用，不自动写入。")
    target = profile.path.with_name(key + ".js")
    if (
        target.is_symlink()
        or not target.is_file()
        or target.name.lower() == "script.js"
    ):
        raise Problem("脚本路径不安全。")
    return target


def replace(path, old, new):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        tmp.write(new)
    try:
        if path.read_bytes() != old:
            raise Problem("目标已变动，未覆盖。")
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def install(profile, server):
    target = script_path(profile)
    raw = target.read_bytes()
    if not re.fullmatch(
        r"\s*(?:// Define main function \(script entry\)\s*)?function\s+main\(\s*config\s*,\s*profileName\s*\)\s*\{\s*return\s+config\s*;?\s*\}\s*",
        raw.decode("utf-8-sig"),
    ):
        raise Problem("已有非默认脚本，为防止覆盖之前的定制，请使用导出副本。")
    new = profile.patched(server, True)
    backup = target.with_suffix(".js.clashmedic.bak")
    with backup.open("xb") as f:
        f.write((digest(new) + "\n" + digest(raw) + "\n").encode() + raw)
    replace(target, raw, new)


def restore(profile):
    target = script_path(profile)
    backup = target.with_suffix(".js.clashmedic.bak")
    if not backup.exists():
        raise Problem("没有本工具创建的备份。")
    current = target.read_bytes()
    a, b, saved = backup.read_bytes().split(b"\n", 2)
    if a != digest(current).encode() or b != digest(saved).encode():
        raise Problem("脚本或备份已变化，停止还原。")
    replace(target, current, saved)
    backup.unlink()
