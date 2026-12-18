"""Package a built Windows directory and launch an extracted smoke test."""

import os
import subprocess
import tempfile
import tomllib
import zipfile
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    src = root / "dist" / ("v" + version) / "ClashMedic"
    out = root / "dist" / f"ClashMedic-v{version}-Windows-x64.zip"
    files = sorted(p for p in src.rglob("*") if p.is_file())
    if not (src / "ClashMedic.exe").exists() or not (src / "README.md").exists():
        raise RuntimeError("Build first with build.cmd")
    for p in files:
        if p.is_symlink() or p.suffix.lower() in {
            ".yaml",
            ".yml",
            ".log",
            ".bak",
            ".db",
            ".js",
            ".env",
            ".json",
        }:
            raise RuntimeError("Unexpected file in distribution")
    readme_txt = (
        f"ClashMedic v{version}（Windows x64 免安装版）\r\n"
        "\r\n"
        "【使用前必读】\r\n"
        "1. 请先将整个压缩包完整解压到本地文件夹，不要直接在压缩包里双击运行。\r\n"
        "2. 移动程序时请保持 ClashMedic.exe 和旁边的 _internal 文件夹在同一个目录。\r\n"
        "3. 双击 ClashMedic.exe 启动（无需安装 Python，程序不含订阅与 Mihomo 内核）。\r\n"
        "\r\n"
        "【使用步骤】\r\n"
        "第 1 步：在“订阅”下拉框选中你的 Clash Verge 订阅（或点击“打开 YAML”）。\r\n"
        "第 2 步：点击绿色“开始诊断”，程序会在独立临时内核中自动对比原配置与 223.5.5.5 节点 DNS。\r\n"
        "第 3 步：如果确认节点稳定恢复，点击“一键修复订阅”（自动备份、随时可还原），\r\n"
        "        然后回到 Clash Verge 重新加载该订阅即可。详细说明见 README.md。\r\n"
    )
    with tempfile.TemporaryDirectory(prefix="ClashMedic-check-", dir=out.parent) as tmp:
        archive = Path(tmp) / out.name
        with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
            for p in files:
                z.write(p, p.relative_to(src.parent))
            z.writestr("ClashMedic/先读我.txt", readme_txt.encode("utf-8-sig"))
        with zipfile.ZipFile(archive) as z:
            if z.testzip() is not None:
                raise RuntimeError("CRC failure")
            z.extractall(tmp)
        env = os.environ.copy()
        for name in ["APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"]:
            env[name] = str(Path(tmp) / name)
        env["PATH"] = str(Path(os.environ["SYSTEMROOT"]) / "System32")
        subprocess.run(
            [str(Path(tmp) / "ClashMedic" / "ClashMedic.exe"), "--smoke-test"],
            env=env,
            cwd=tmp,
            timeout=25,
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=True,
        )
        archive.replace(out)
    print(out, round(out.stat().st_size / 1048576, 1), "MiB")


if __name__ == "__main__":
    main()
