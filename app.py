"""نقطة تشغيل Sona Windows."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# تحديث صغير (كود بس) لو متجهّز: نرجع لو آخر فتح بيه فشل، نفعّل
# المستني، ونحمّل باكدج sona الجديد قبل المضمّن. أي غلطة = رجوع
# للكود المضمّن بدل ما البرنامج ما يفتحش.
_update_path = None
try:
    from sona import selfupdate as _selfupdate
    _dl_root = _selfupdate.read_download_root_pointer()
    _selfupdate.rollback_if_boot_failed(download_root=_dl_root)
    _update_path = _selfupdate.activate_pending(download_root=_dl_root) \
        or _selfupdate.active_update_path(download_root=_dl_root)
    if _update_path:
        sys.path.insert(0, _update_path)
        for _mod in [m for m in sys.modules
                     if m == "sona" or m.startswith("sona.")]:
            del sys.modules[_mod]
        import sona as _sona_check  # noqa: F401  (نتأكد إنه بيستورد)
except Exception:
    if _update_path and _update_path in sys.path:
        sys.path.remove(_update_path)
    for _mod in [m for m in sys.modules
                 if m == "sona" or m.startswith("sona.")]:
        del sys.modules[_mod]
    try:
        from sona import selfupdate as _su
        _su.rollback_if_boot_failed(
            download_root=_su.read_download_root_pointer())
    except Exception:
        pass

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
    try:
        from sona import selfupdate
        selfupdate.mark_boot_ok(
            download_root=selfupdate.read_download_root_pointer())
    except Exception:
        pass
    code = app.exec()
    library.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
