from pathlib import Path

from PySide6.QtWidgets import QApplication

from clashmedic.ui import logo

app = QApplication([])
Path("assets").mkdir(exist_ok=True)
assert logo().save("assets/ClashMedic.ico", "ICO")
