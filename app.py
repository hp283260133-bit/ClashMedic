import sys

from PySide6.QtWidgets import QApplication

from clashmedic.ui import Window

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("ClashMedic")
    app.setStyle("Fusion")
    w = Window()
    if "--smoke-test" in sys.argv:
        w.ensurePolished()
        app.processEvents()
        sys.exit(0 if not w.grab().isNull() and w.pick.count() else 1)
    w.show()
    sys.exit(app.exec())
