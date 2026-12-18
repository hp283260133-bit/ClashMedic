import threading
import time
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .engine import advised, compare, flaky_count, report, summary
from .profile import (
    MAX_NODES,
    Problem,
    Profile,
    address,
    detect_proxy_port,
    find_core,
    list_interfaces,
    profiles,
    save_copy,
)
from .repair import install, restore, script_path

DNS_PRESETS = [
    ("223.5.5.5（阿里 · 推荐）", "223.5.5.5"),
    ("119.29.29.29（腾讯）", "119.29.29.29"),
    ("223.6.6.6（阿里备用）", "223.6.6.6"),
    ("114.114.114.114（114）", "114.114.114.114"),
]
DNS_LABEL_TO_IP = dict(DNS_PRESETS)

STYLE = """
QWidget{background:#f4f7fa;color:#173345;font-family:'Microsoft YaHei UI';font-size:14px}
QFrame#panel,QFrame#panel QLabel{background:white}
QFrame#panel{border:1px solid #dbe4ea;border-radius:12px}
QFrame#subpanel,QFrame#subpanel QLabel{background:#f8fbfd}
QFrame#subpanel{border:1px dashed #cddae2;border-radius:8px}
QLabel#brand{font-family:'Segoe UI';font-size:24px;font-weight:700}
QLabel#section{font-size:17px;font-weight:700}
QLabel#muted{color:#546d7d;font-size:13px}
QLabel#warn{color:#b45309;font-size:13px;font-weight:600}
QLabel#number{font-size:26px;font-weight:700;color:#047869}
QLabel#pill{color:#006d5b;background:#d9efe9;border-radius:10px;padding:4px 12px;font-size:12px}
QPushButton,QComboBox,QLineEdit{border:1px solid #cad7df;border-radius:7px;padding:7px 10px;background:white;min-height:20px}
QPushButton:hover{background:#e4f5f1;border:1px solid #008574}
QPushButton#go{background:#006e60;color:white;font-weight:bold;border:1px solid #006e60;padding:8px 20px}
QPushButton#go:hover{background:#00594e}
QPushButton#go:disabled{color:#b7c9c5;background:#9abbb5;border-color:#9abbb5}
QPushButton#subtle{background:#f7fafc;color:#3b5566}
QPushButton:disabled,QComboBox:disabled,QLineEdit:disabled{color:#8395a1;background:#eef2f5;border-color:#e2e9ed}
QHeaderView::section{background:#eef3f7;color:#476171;border:none;padding:9px;font-weight:bold;font-size:13px}
QTableWidget{border:0;background:white;alternate-background-color:#f7f9fc;selection-background-color:#e1f2ee;selection-color:#142e3d}
QProgressBar{border:none;background:#dae5eb;border-radius:3px}
QProgressBar::chunk{background:#008b76;border-radius:3px}
QComboBox QAbstractItemView{background:white;selection-background-color:#006e60;selection-color:white}
"""


def label(s, style="muted"):
    x = QLabel(s)
    x.setTextFormat(Qt.PlainText)
    x.setObjectName(style)
    return x


def btn(s, f, style="", tip=""):
    b = QPushButton(s)
    b.setObjectName(style)
    b.setCursor(Qt.PointingHandCursor)
    if tip:
        b.setToolTip(tip)
    b.clicked.connect(lambda: f())
    return b


def line(*items):
    row = QHBoxLayout()
    row.setSpacing(10)
    for x in items:
        if x is None:
            row.addStretch()
        elif isinstance(x, tuple):
            row.addWidget(*x)
        else:
            row.addWidget(x)
    return row


def panel(name="panel"):
    p = QFrame()
    p.setObjectName(name)
    layout = QVBoxLayout(p)
    layout.setContentsMargins(18, 14, 18, 14)
    layout.setSpacing(10)
    return p, layout


def logo():
    pm = QPixmap(80, 80)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#006e60"))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(1, 1, 78, 78, 20, 20)
    p.setPen(QPen(QColor("white"), 6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolyline(
        QPolygonF(
            [
                QPointF(x, y)
                for x, y in [(13, 42), (27, 42), (35, 21), (46, 59), (54, 39), (67, 39)]
            ]
        )
    )
    p.end()
    return pm


def error(exc):
    if isinstance(exc, Problem):
        return str(exc)
    if isinstance(exc, FileExistsError):
        return "同名文件或备份已存在，请先还原或换一个文件名。"
    if isinstance(exc, PermissionError):
        return "没有读写权限，请换一个保存位置。"
    return "操作未完成，请检查配置文件或内核路径。错误类型：" + type(exc).__name__


class Task(QThread):
    step = Signal(int, int, str)

    def __init__(self, fn, kind="compare"):
        super().__init__()
        self.fn = fn
        self.kind = kind
        self.cancel = threading.Event()
        self.result = None
        self.failure = ""

    def run(self):
        try:
            self.result = self.fn(self.step.emit, self.cancel)
        except Exception as e:
            self.failure = error(e)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"ClashMedic  ·  节点 DNS 诊断与修复 (v{__version__})")
        self.resize(1040, 740)
        self.setStyleSheet(STYLE)
        self.p = None
        self.job = None
        self.pending_close = False
        self.rows = []
        base = QVBoxLayout(self)
        base.setContentsMargins(24, 18, 24, 18)
        base.setSpacing(12)

        # Header
        pm = logo()
        self.setWindowIcon(QIcon(pm))
        ico = QLabel()
        ico.setPixmap(pm.scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.verifyButton = btn(
            "验证当前代理",
            self.verify,
            tip="检测本机正在运行的代理端口能否正常访问常用网站",
        )
        self.helpButton = btn("使用说明", self.show_help, "subtle")
        base.addLayout(
            line(
                ico,
                label("ClashMedic", "brand"),
                label("  /  节点 DNS 诊断与修复"),
                None,
                label(f"本地运行  ·  v{__version__}", "pill"),
                self.verifyButton,
                self.helpButton,
            )
        )

        # Primary configuration panel
        self.ctrl, options = panel()
        base.addWidget(self.ctrl)

        self.pick = QComboBox()
        self.pick.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pick.setMinimumContentsLength(12)
        self.pick.currentIndexChanged.connect(self.select)

        self.dns = QComboBox()
        self.dns.setEditable(True)
        for text, ip in DNS_PRESETS:
            self.dns.addItem(text, ip)
        self.dns.setMinimumWidth(235)
        self.dns.lineEdit().setCursorPosition(0)
        self.dns.currentIndexChanged.connect(
            lambda *_: self.dns.lineEdit().setCursorPosition(0)
        )
        self.dns.setToolTip("可直接选推荐公共 DNS，也可手动输入其他公共 IPv4 地址")

        self.advBtn = btn(
            "高级设置 ▾",
            self.toggle_advanced,
            "subtle",
            tip="展开或收起网卡、测试速度与内核路径设置",
        )
        options.addLayout(
            line(
                label("订阅"),
                (self.pick, 2),
                btn("刷新", self.reload_profiles, "subtle", "重新扫描 Clash Verge 本地订阅"),
                btn("打开 YAML", self.open_file, tip="选择电脑上任意本地 Clash / Mihomo 配置文件"),
                label("修复 DNS"),
                self.dns,
                self.advBtn,
            )
        )

        # Collapsible advanced panel
        self.advBox, advLayout = panel("subpanel")
        advLayout.setContentsMargins(14, 10, 14, 10)
        self.nic = QComboBox()
        self.nic.setEditable(True)
        self.nic.addItems(list_interfaces())
        self.nic.setMinimumWidth(140)
        self.nic.setToolTip("已自动优先列出当前已连接的物理网卡，一般无需修改")

        self.speed = QComboBox()
        self.speed.addItems(["快速 · 18 并发（推荐）", "稳妥 · 6 并发"])
        self.speed.setToolTip("如遇到机场限流或结果偶发波动，可改用稳妥模式复测")

        self.exe = QLineEdit(find_core())
        self.exe.setPlaceholderText("请选择本机的 verge-mihomo.exe 或 mihomo.exe")

        advLayout.addLayout(
            line(
                label("物理网卡"),
                self.nic,
                label("测试速度"),
                self.speed,
                label("Mihomo 内核"),
                (self.exe, 1),
                btn("浏览", self.core),
            )
        )
        options.addWidget(self.advBox)

        self.envSummary = label("", "muted")
        options.addWidget(self.envSummary)

        # Auto-expand advanced panel only if core was not auto-detected
        core_found = bool(self.exe.text().strip())
        self.advBox.setVisible(not core_found)
        self.advBtn.setText("高级设置 ▴" if not core_found else "高级设置 ▾")

        for w in (self.dns, self.nic):
            w.currentTextChanged.connect(self.clear)
        self.speed.currentIndexChanged.connect(self.clear)
        self.exe.textChanged.connect(self.clear)

        # Action bar
        self.info = label("")
        self.go = btn("开始诊断", self.start, "go")
        self.stop = btn("停止", self.abort)
        self.stop.hide()
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.elapsed = label("")
        self.timer.timeout.connect(self.tick)
        base.addLayout(line((self.info, 1), self.elapsed, self.stop, self.go))

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setValue(0)
        base.addWidget(self.bar)

        # Summary cards
        cards = QHBoxLayout()
        self.nums = []
        for title in (
            "节点数 / 入口数",
            "原配置通过",
            "更换 DNS 后通过",
            "恢复 / 回退风险",
        ):
            p, lay = panel()
            lay.setSpacing(1)
            n = label("—", "number")
            lay.addWidget(label(title))
            lay.addWidget(n)
            self.nums.append(n)
            cards.addWidget(p)
        base.addLayout(cards)

        # Main table panel
        p, lay = panel()
        base.addWidget(p, 1)
        self.export = btn(
            "导出脱敏报告",
            self.save_report,
            "subtle",
            tip="导出不含节点名、域名、IP 和密码的 JSON 诊断报告，便于反馈问题",
        )
        lay.addLayout(
            line(
                label("节点对照结果", "section"),
                label("  每个节点测 4 轮（原配置 2 次 / 修复 DNS 2 次）· 单位 ms"),
                None,
                self.export,
            )
        )
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.empty = label("", "muted")
        self.empty.setAlignment(Qt.AlignCenter)
        self.stack.addWidget(self.empty)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["节点", "协议", "原配置 (ms)", "更换 DNS 后 (ms)", "解析 IP 数", "结论"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.stack.addWidget(self.table)

        # Bottom repair bar
        self.status = label("等待选择订阅")
        self.status.setWordWrap(True)
        self.rollback = btn(
            "还原原脚本",
            self.undo,
            "subtle",
            tip="将 Clash Verge 订阅专属脚本还原为修复前的备份",
        )
        self.exportYamlBtn = btn(
            "导出修复 YAML",
            lambda: self.save(False),
            tip="生成只修改了节点 DNS 的新 YAML 文件，适合手机或其他客户端导入",
        )
        self.exportJsBtn = btn(
            "导出覆写脚本 (.js)",
            lambda: self.save(True),
            "subtle",
            tip="生成仅修改节点 DNS 的 JS 覆写脚本",
        )
        self.applyBtn = btn(
            "一键修复订阅",
            self.apply,
            "go",
            tip="备份并写入当前 Clash Verge 订阅的专属脚本（不会覆盖自定义脚本）",
        )
        self.actions = [self.exportYamlBtn, self.exportJsBtn, self.applyBtn]
        base.addLayout(
            line((self.status, 1), self.rollback, self.exportJsBtn, self.exportYamlBtn, self.applyBtn)
        )
        base.addWidget(
            label(
                "安全提示：诊断在独立临时内核中运行，不切换系统代理、不上传隐私。鼠标悬停表格可查看节点名和解析 IP。"
            )
        )
        self.reload_profiles()

    def selected_dns(self):
        raw = self.dns.currentText().strip()
        if raw in DNS_LABEL_TO_IP:
            return DNS_LABEL_TO_IP[raw]
        return raw

    def toggle_advanced(self):
        vis = not self.advBox.isVisible()
        self.advBox.setVisible(vis)
        self.advBtn.setText("高级设置 ▴" if vis else "高级设置 ▾")
        self.update_env_summary()

    def update_env_summary(self):
        exe = self.exe.text().strip()
        nic = self.nic.currentText().strip() or "未设置"
        speed = "快速模式" if self.speed.currentIndex() == 0 else "稳妥模式"
        if exe and Path(exe).is_file():
            self.envSummary.setObjectName("muted")
            self.envSummary.setText(
                f"环境就绪：网卡 {nic}  ·  内核 {Path(exe).name}  ·  {speed}（如需调整请点“高级设置”）"
            )
        else:
            self.envSummary.setObjectName("warn")
            self.envSummary.setText(
                "未自动检测到 Mihomo 内核：请在“高级设置”中点击“浏览”，选择 Clash Verge 目录中的 verge-mihomo.exe 或 mihomo.exe。"
            )
        self.envSummary.style().unpolish(self.envSummary)
        self.envSummary.style().polish(self.envSummary)

    def reload_profiles(self):
        prev = self.pick.currentData()
        self.pick.blockSignals(True)
        self.pick.clear()
        self.pick.addItem("请选择 Clash Verge 本地订阅…", None)
        found = profiles()
        for title, path in found:
            self.pick.addItem(title, str(path))
        if prev and self.pick.findData(prev) >= 0:
            self.pick.setCurrentIndex(self.pick.findData(prev))
        self.pick.blockSignals(False)
        self.select()

    def clear(self, *args):
        self.elapsed.clear()
        self.rows = []
        self.stack.setCurrentIndex(0)
        self.table.setRowCount(0)
        self.bar.setValue(0)
        self.update_env_summary()
        self.empty.setText(
            "① 选择上方的订阅（或打开本地 YAML）   →   ② 点击“开始诊断”   →   ③ 确认有效后“一键修复”\n"
            "测试在临时独立内核中进行，不会中断当前网络。"
        )
        for n in self.nums:
            n.setText("—")
        for b in [*self.actions, self.export, self.rollback, self.go]:
            b.setEnabled(False)
        self.rollback.hide()
        self.status.setText("第 1 步：请先选择一个订阅配置。")
        self.info.setText(
            "支持 Clash Verge 本地订阅与普通 Clash / Mihomo YAML，选择文件不会联网。"
        )
        if self.p:
            count = len(self.p.nodes)
            self.nums[0].setText(f"{count} / {len(self.p.groups)}")
            extra = (
                f"（节点较多，本次将测试前 {MAX_NODES} 个）"
                if self.p.truncated
                else ""
            )
            self.info.setText(
                f"第 2 步：{self.p.hint} · 共 {count} 个节点{extra}"
            )
            self.empty.setText(
                f"已载入配置，共 {count} 个有效节点。\n"
                "点击右侧绿色“开始诊断”，将自动对比原配置与更换 DNS 后的连通情况。"
            )
            self.status.setText("配置已就绪，点击上方“开始诊断”即可开始测试。")
            self.go.setEnabled(bool(self.p.doc.get("dns", {}).get("enable")))
            try:
                has_bak = script_path(self.p).with_suffix(".js.clashmedic.bak").exists()
                self.rollback.setVisible(has_bak)
                self.rollback.setEnabled(has_bak)
            except Exception:
                self.rollback.hide()

    def select(self, *args):
        path = self.pick.currentData()
        self.p = None
        try:
            if path:
                self.p = Profile.open(path)
        except Exception as exc:
            self.warn(exc)
        self.clear()

    def open_file(self):
        path = QFileDialog.getOpenFileName(
            self, "打开本地 Clash / Mihomo 配置文件", "", "YAML (*.yaml *.yml)"
        )[0]
        if path:
            existing = self.pick.findData(path)
            if existing >= 0:
                self.pick.setCurrentIndex(existing)
            else:
                self.pick.addItem(Path(path).name, path)
                self.pick.setCurrentIndex(self.pick.count() - 1)

    def core(self):
        path = QFileDialog.getOpenFileName(
            self, "选择本机 Mihomo 内核", "", "内核 (*.exe)"
        )[0]
        if path:
            self.exe.setText(path)

    def warn(self, e):
        QMessageBox.warning(self, "ClashMedic", error(e))

    def ask(self, s):
        return (
            QMessageBox.question(
                self, "确认操作", s, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            == QMessageBox.Yes
        )

    def show_help(self):
        QMessageBox.information(
            self,
            "使用说明",
            "ClashMedic 适用于同一份订阅在某一网络下可用、切换到另一网络环境后大面积超时的场景，"
            "用来判断问题是否出在节点解析 DNS，并尝试在异常网络下进行安全修复。\n\n"
            "第 1 步：选择订阅\n"
            "在“订阅”下拉框里选中需要排查的 Clash Verge 订阅（或点“打开 YAML”选择本地配置文件）。\n\n"
            "第 2 步：开始诊断\n"
            "默认已预填阿里 DNS（223.5.5.5）并自动识别物理网卡与 Mihomo 内核，点击绿色“开始诊断”。\n"
            "程序会在独立临时内核中对比“原配置”与“更换 DNS 后”的节点延迟，不影响当前网络连接。\n\n"
            "第 3 步：应用修复\n"
            "若结果确认更换 DNS 后节点稳定恢复，点击右下角“一键修复订阅”（自动备份原脚本，随时可还原），"
            "随后回到 Clash Verge 重新加载该订阅，并用右上角“验证当前代理”确认生效。\n\n"
            "提示：如需用于手机或其他客户端，可点击“导出修复 YAML”。",
        )

    def start(self):
        try:
            p = self.p
            server = address(self.selected_dns())
            exe = self.exe.text().strip()
            nic = self.nic.currentText().strip()
            idx = p.targets()
            workers = (18, 6)[self.speed.currentIndex()]
            if not Path(exe).is_file():
                self.advBox.setVisible(True)
                self.advBtn.setText("高级设置 ▴")
                raise Problem("未找到 Mihomo 内核，请先在“高级设置”中选择内核文件。")
            if not nic:
                self.advBox.setVisible(True)
                self.advBtn.setText("高级设置 ▴")
                raise Problem("请在“高级设置”中选择或填写当前联网的物理网卡名称。")
            if not self.ask(
                f"即将诊断“{self.pick.currentText()}”中的 {len(idx)} 个节点（共 {len(idx) * 4} 次测速请求）。\n\n"
                f"修复 DNS：{server}    网卡：{nic}\n"
                f"测试不会切换系统代理，仅消耗极少量测速流量。确定开始吗？"
            ):
                return
            self.clear()
            self.empty.setText("正在启动独立临时内核进行对照诊断…\n当前上网不受影响，可随时点击“停止”。")
            self.run_task(
                lambda progress, cancel: compare(
                    p, idx, server, nic, exe, progress, cancel, workers
                ),
                kind="compare",
            )
        except Exception as exc:
            self.warn(exc)

    def run_task(self, fn, kind="compare"):
        is_compare = kind == "compare"
        self.ctrl.setEnabled(False)
        self.go.setVisible(not is_compare)
        self.go.setEnabled(False)
        self.verifyButton.setEnabled(False)
        self.stop.setVisible(is_compare)
        self.stop.setEnabled(True)
        if is_compare:
            self.started = time.monotonic()
            self.timer.start()
            self.tick()
        self.job = Task(fn, kind)
        self.actionStates = [
            x.isEnabled() for x in [*self.actions, self.export, self.rollback]
        ]
        for x in [*self.actions, self.export, self.rollback]:
            x.setEnabled(False)
        self.job.step.connect(self.progress)
        self.job.finished.connect(self.done)
        self.job.start()

    def tick(self):
        self.elapsed.setText(f"用时 {time.monotonic() - self.started:.1f} 秒")

    def progress(self, a, b, s):
        if self.job is None or self.job.cancel.is_set():
            return
        self.bar.setValue(int(a * 100 / b) if b else 0)
        self.status.setText(s)

    def abort(self):
        if self.job:
            self.job.cancel.set()
        self.stop.setEnabled(False)
        self.status.setText("正在停止当前测速…")

    def done(self):
        if self.timer.isActive():
            self.timer.stop()
            self.tick()
        j = self.job
        self.job = None
        self.ctrl.setEnabled(True)
        for x, state in zip(
            [*self.actions, self.export, self.rollback], self.actionStates
        ):
            x.setEnabled(state)
        self.verifyButton.setEnabled(True)
        self.stop.hide()
        self.go.show()
        self.go.setEnabled(bool(self.p and self.p.doc.get("dns", {}).get("enable")))
        if self.pending_close:
            self.close()
            return
        if j.kind != "compare":
            if j.failure:
                QMessageBox.warning(self, "验证当前代理", j.failure)
            elif isinstance(j.result, str):
                QMessageBox.information(self, "当前代理验证结果", j.result)
            return
        if j.failure or j.cancel.is_set():
            self.status.setText(j.failure or "已停止诊断。")
            self.empty.setText(self.status.text())
            return
        self.display(j.result)

    def display(self, rows):
        self.rows = rows
        self.stack.setCurrentIndex(1)
        self.table.setRowCount(len(rows))
        self.bar.setValue(100)
        a, b, recovered, risk = summary(rows)
        flaky = flaky_count(rows)
        for n, v in zip(
            self.nums[1:],
            [f"{a} / {len(rows)}", f"{b} / {len(rows)}", f"{recovered} / {risk}"],
        ):
            n.setText(v)
        for i, r in enumerate(rows):

            def fmt(xs):
                return " / ".join(str(x or "超时") for x in xs)

            def count(xs):
                return str(len(xs)) if xs else "—"

            for k, v in enumerate(
                [
                    f"节点 {r.number} · 入口 {r.entry}",
                    r.protocol,
                    fmt(r.before),
                    fmt(r.after),
                    count(r.old_ips) + " → " + count(r.new_ips),
                    r.verdict,
                ]
            ):
                item = QTableWidgetItem(v)
                item.setTextAlignment(Qt.AlignCenter)
                if k == 0:
                    item.setToolTip(
                        "节点名："
                        + str(self.p.nodes[r.number - 1]["name"])[:80].replace("<", "")
                    )
                if k == 4:
                    item.setToolTip(
                        "原配置解析："
                        + (", ".join(r.old_ips) or "未捕获")
                        + "\n修复后解析："
                        + (", ".join(r.new_ips) or "未捕获")
                    )
                if k == 5:
                    color = (
                        "#007563"
                        if v in ("均通过", "恢复")
                        else "#b4690e"
                        if v == "波动"
                        else "#ae4f21"
                    )
                    item.setForeground(QColor(color))
                self.table.setItem(i, k, item)
        self.export.setEnabled(True)
        ok = advised(rows)
        for x in self.actions:
            x.setEnabled(ok)
        can_apply = ok
        try:
            script_path(self.p)
        except Exception:
            can_apply = False
        self.applyBtn.setEnabled(can_apply)

        if ok:
            tip = (
                "点击右侧“一键修复订阅”，然后在 Clash Verge 中重新加载即可生效。"
                if can_apply
                else "点击右侧“导出修复 YAML”后导入你的客户端使用。"
            )
            if flaky:
                self.status.setText(
                    f"诊断有效：{recovered} 个节点稳定恢复（另有 {flaky} 个节点偶发波动，无回退）。{tip}"
                )
            else:
                self.status.setText(
                    f"诊断通过：{recovered} 个节点稳定恢复，无回退风险！{tip}"
                )
        elif risk:
            self.status.setText(
                f"检测到 {risk} 个节点有回退风险，不建议直接更换该 DNS，请保持原配置或换一个 DNS 再试。"
            )
        elif a == len(rows) and b == len(rows):
            self.status.setText("原配置下全部节点已经正常连通，无需修复。")
        else:
            self.status.setText(
                "更换该 DNS 后未看到稳定改善（或波动较多），建议保持原配置，或在“高级设置”切换稳妥模式 / 换一个 DNS 重测。"
            )

    def save_report(self):
        f = QFileDialog.getSaveFileName(
            self, "另存脱敏诊断报告", "ClashMedic-report.json", "JSON (*.json)"
        )[0]
        if f:
            try:
                with open(f, "x", encoding="utf8") as out:
                    out.write(report(self.rows, address(self.selected_dns())))
                self.status.setText("脱敏报告已保存（不含节点名、域名、IP 或凭据）。")
            except Exception as e:
                self.warn(e)

    def save(self, js):
        if not js and not self.ask(
            "导出的 YAML 文件包含订阅凭据，请保存在私人目录，切勿上传到公开仓库。\n"
            "提示：该本地副本不会随机场自动更新。确定继续导出吗？"
        ):
            return
        ext = "js" if js else "yaml"
        f = QFileDialog.getSaveFileName(
            self, "另存修复文件", "ClashMedic-fixed." + ext, "文件 (*." + ext + ")"
        )[0]
        if f:
            try:
                save_copy(self.p, f, self.selected_dns(), js)
                self.status.setText("修复文件已保存，原订阅文件未被修改。")
            except Exception as e:
                self.warn(e)

    def apply(self):
        try:
            target = script_path(self.p)
            if self.ask(
                "将自动备份原脚本，并写入仅修改节点 DNS 的覆写脚本（如果原脚本包含你的自定义代码，会自动拒绝覆盖）：\n\n"
                + str(target)
                + "\n\n写入后，请回到 Clash Verge 重新加载该订阅即可生效。确定继续吗？"
            ):
                install(self.p, self.selected_dns())
                self.rollback.show()
                self.rollback.setEnabled(True)
                self.applyBtn.setEnabled(False)
                self.status.setText(
                    "已一键修复并备份原脚本！请回到 Clash Verge 重新加载该订阅，然后可点右上角“验证当前代理”确认。"
                )
        except Exception as e:
            self.warn(e)

    def undo(self):
        try:
            if self.ask("确定将当前订阅的专属脚本还原为修复前的版本？"):
                restore(self.p)
                self.clear()
                self.status.setText("已还原原脚本，请回到 Clash Verge 重新加载订阅。")
        except Exception as e:
            self.warn(e)

    def verify(self):
        from .verify import check_current

        default_port = detect_proxy_port()
        n, ok = QInputDialog.getInt(
            self,
            "验证当前代理",
            "本机代理端口（已尝试自动读取 Clash Verge 混合端口）",
            default_port,
            1,
            65535,
        )
        if ok and self.ask(
            f"将通过本机代理 127.0.0.1:{n} 测试 Google、Gmail、Gemini、ChatGPT 等公开页面。\n"
            "注意：检测的是你当前正在运行的代理客户端，与上方选择的 YAML 文件无关。开始检测吗？"
        ):
            self.run_task(lambda p, c: check_current(n), kind="verify")

    def closeEvent(self, event):
        if self.job:
            self.pending_close = True
            self.abort()
            event.ignore()
        else:
            event.accept()
