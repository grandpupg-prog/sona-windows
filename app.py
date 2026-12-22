"""نقطة تشغيل Sona Windows."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from sona import APP_NAME
from sona.library import Library
from sona.ui import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setLayoutDirection(Qt.RightToLeft)
    icon = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "assets", "icon.png")
    if os.path.isfile(icon):
        app.setWindowIcon(QIcon(icon))
    library = Library()
    window = MainWindow(library)
    window.show()
    code = app.exec()
    library.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
