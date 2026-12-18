# ClashMedic

![Platform](https://img.shields.io/badge/platform-Windows%20x64-0078D6)
![Python](https://img.shields.io/badge/python-3.12%2B-3776AB)
![License](https://img.shields.io/badge/license-MIT-006e60)
![Version](https://img.shields.io/badge/version-v0.2.0-047869)

**针对同一份 VPN / 代理订阅在一个网络环境下正常可用、切换到另一个网络环境后大面积超时不可用的场景，尝试在不可用网络下进行节点 DNS 对比诊断与安全修复的 Windows 本地工具。**

> A local Windows diagnostics & safe DNS repair tool for Clash / Mihomo — built for cases where the same VPN/proxy subscription works on one network but fails on another.

## 适用场景

很多代理订阅在手机热点或家庭宽带下完全正常，但切到校园网、公司网或某些运营商宽带后，大批节点同时超时无法连接。常见原因之一是订阅中的节点域名解析 DNS（`dns.proxy-server-nameserver`）指向了本机回环或当前网络下异常的解析服务。

**ClashMedic** 会在当前异常网络下启动**完全隔离的临时 Mihomo 内核**，保持节点、Hosts、测试目标与物理网卡不变，仅对节点 DNS 做单变量 ABBA 对照测试（原配置 vs 候选公共 DNS，如 `223.5.5.5`）；只有在确认更换 DNS 能带来稳定恢复且无回退风险时，才开放安全修复与导出。

![ClashMedic 界面预览](docs/preview.png)

---

## 快速使用

1. **启动程序**
   - 下载 Release 并完整解压到本地目录（保留 `ClashMedic.exe` 与相邻的 `_internal` 目录），双击 `ClashMedic.exe` 启动；或通过源码使用 `uv run python app.py` 运行。
   - 程序本身**不包含**任何订阅和 Mihomo 内核，启动时自动识别本机已安装的 Clash Verge / Mihomo Party 内核，并自动识别当前已连接的物理网卡。
2. **选择订阅并开始诊断**
   - 在顶部「订阅」下拉框选择本地 Clash Verge 订阅（或点击「打开 YAML」选择任意本地配置文件）。
   - 「修复 DNS」默认预填 `223.5.5.5（阿里 · 推荐）`，也可选择或手动输入其他公共 IPv4 DNS，点击绿色 **开始诊断**。
   - 程序会对订阅中的所有有效节点（单次上限 120 个）执行 **4 轮 ABBA 对称测试**（原配置 → 修复 DNS → 修复 DNS → 原配置），全程不切换系统代理，不影响当前网络。
3. **应用修复与验证**
   - **Clash Verge 用户**：确认节点稳定恢复后，点击右下角 **一键修复订阅**（会自动备份原脚本，随时可点 **还原原脚本** 撤销），回到 Clash Verge 重新加载该订阅即可生效。
   - **其他客户端 / 移动端用户**：点击 **导出修复 YAML** 或 **导出覆写脚本 (.js)** 导入目标客户端。
   - **验证生效**：客户端重载订阅后，点击右上角 **验证当前代理**，自动读取本机代理端口检测常用站点连通性。

---

## 如何读懂诊断结果

测试调用临时 Mihomo 内核的延迟接口请求 `https://www.gstatic.com/generate_204`（单次超时 6 秒），表内数值为请求耗时（单位 ms）：

| 结论 | 含义 |
| --- | --- |
| **恢复** | 原配置 2 次均超时，更换 DNS 后 2 次全部通过 |
| **均通过** | 原配置与更换 DNS 后 4 次均正常（通常无需修改 DNS） |
| **均失败** | 4 次均超时（可能并非节点 DNS 引起，或节点本身失效） |
| **有回退风险** | 原配置至少成功过 1 次，但更换 DNS 后出现失败（**自动禁止推荐修复**） |
| **波动** | 两次测速一次通一次超时，网络不稳定（可在「高级设置」切换 6 并发稳妥模式复测） |

- 鼠标悬停在表格「节点」列可查看完整节点名，悬停在「解析 IP 数」列可查看原配置与修复后分别解析到的 IP 列表。
- **解锁修复条件**：存在稳定恢复的节点、通过总数增加、**0 回退风险**，且波动节点占比不超过 10%（小批量测试要求 0 波动）。

---

## 隐私与安全设计

- **本地运行、零上传**：订阅仅在本地解析；诊断时仅向所选 DNS 查询节点域名并访问 `www.gstatic.com/generate_204`。
- **不破坏原订阅**：
  - **导出 YAML** 仅修改 `dns.proxy-server-nameserver` 字段，写入前会重新解析并校验其余所有配置项未被改动，且拒绝覆盖已有文件。
  - **一键修复订阅** 仅针对 Clash Verge 独占且未修改过的默认空模板脚本写入；检测到自定义脚本或共享脚本会自动拒绝覆盖。写入前先生成带双 SHA-256 校验值的 `.js.clashmedic.bak` 备份并原子替换。
- **临时文件自动清理**：独立测试内核生成的临时配置在内核就绪后立即删除，退出时自动回收临时目录。
- **脱敏报告**：点击「导出脱敏报告」生成的 JSON 不含节点名称、入口域名、IP 地址、订阅链接或凭据，可直接用于 Issue 反馈。
- **注意**：导出的修复 YAML 副本包含节点凭据，请保存在私人目录，**切勿上传至公开仓库**。

---

## 常见问题（FAQ）

- **Q：未自动检测到 Mihomo 内核怎么办？**
  点击「高级设置 ▾」→「浏览」，选择本机 Clash Verge 目录中的 `verge-mihomo.exe` 或任意可信的 `mihomo.exe`。
- **Q：提示「此订阅没有启用内置 DNS」怎么办？**
  部分订阅文件本身不包含 `dns: { enable: true }`，而是依赖客户端统一接管 DNS，这类订阅无法进行单变量对照测试。
- **Q：支持哪些订阅格式？**
  支持节点直接定义在 `proxies` 列表中的本地 Clash / Mihomo YAML。暂不展开远程 `proxy-providers`，也不支持带 `dialer-proxy` 链式代理或 `proxy-server-nameserver-policy` 专用策略的配置。

---

## 开发与构建

环境要求：Windows x64、Python 3.12+、[uv](https://docs.astral.sh/uv/)。

```powershell
uv sync --locked
uv run python app.py
uv run pytest -q
uv run ruff check .
uv run python app.py --smoke-test
.\build.cmd
```

执行 `.\build.cmd` 会自动读取 `pyproject.toml` 中的版本号，使用 PyInstaller 构建到 `dist\v<version>\ClashMedic\ClashMedic.exe` 并运行冒烟测试（如需生成发布用 ZIP 压缩包，可手动运行 `uv run --locked python package_windows.py`）。

### 目录结构

- `clashmedic/profile.py`：订阅解析、节点过滤、原生 Windows 物理网卡/内核/端口自动识别、YAML 校验导出
- `clashmedic/engine.py`：隔离 Mihomo 进程管理、ABBA 四轮对照测试与诊断判定
- `clashmedic/repair.py`：Clash Verge 订阅专属脚本安全覆写与 SHA-256 校验回滚
- `clashmedic/verify.py`：当前本机代理端口连通性检查
- `clashmedic/ui.py`：PySide6 桌面界面

## License

[MIT](LICENSE)
