from PySide6.QtWidgets import QApplication

from clashmedic.engine import Row
from clashmedic.ui import Window


def test_ui_resets_and_dns_presets(monkeypatch):
    monkeypatch.setattr("clashmedic.ui.profiles", lambda: [])
    monkeypatch.setattr("clashmedic.ui.list_interfaces", lambda: ["WLAN", "以太网"])
    monkeypatch.setattr("clashmedic.ui.find_core", lambda: "")
    app = QApplication.instance() or QApplication([])
    w = Window()
    assert w.selected_dns() == "223.5.5.5"
    assert not hasattr(w, "phoneButton")
    assert not hasattr(w, "range")
    w.pick.addItem("demo", "examples/demo.yaml")
    w.pick.setCurrentIndex(1)
    assert len(w.p.nodes) == 2
    w.display([Row(1, 1, "trojan", [None, None], [301, 302], [], [])])
    assert w.exportYamlBtn.isEnabled() and not w.applyBtn.isEnabled()
    w.dns.setEditText("119.29.29.29")
    assert w.selected_dns() == "119.29.29.29"
    assert not any(b.isEnabled() for b in w.actions)
    assert w.table.rowCount() == 0
    w.close()
    app.processEvents()
