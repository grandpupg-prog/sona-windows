"""اختصارات كيبورد عامة على ويندوز (من أي برنامج).

Ctrl+Alt+Space تشغيل/إيقاف، Ctrl+Alt+Right التالي،
Ctrl+Alt+Left السابق. بتتسجل بـRegisterHotKey من user32،
والرسائل بتوصل للواجهة عبر Qt native event filter.
قابلة للإيقاف من الإعدادات، وبره ويندوز ما بتعملش حاجة.
"""
import sys

# (id, اسم الفعل, وصف عربي)
HOTKEYS = [
    (1, "toggle", "Ctrl+Alt+Space — تشغيل/إيقاف"),
    (2, "next", "Ctrl+Alt+Right — الأغنية اللي بعدها"),
    (3, "previous", "Ctrl+Alt+Left — الأغنية اللي قبلها"),
]

_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_NOREPEAT = 0x4000
_VK_SPACE = 0x20
_VK_RIGHT = 0x27
_VK_LEFT = 0x25
_KEYS = {1: _VK_SPACE, 2: _VK_RIGHT, 3: _VK_LEFT}
WM_HOTKEY = 0x0312


def is_windows(system=None):
    return (system or sys.platform).startswith("win")


class GlobalHotkeys:
    """يسجّل الاختصارات العامة على ويندوز. register() يرجع قائمة
    الأفعال اللي اتسجلت فعلاً (لو اختصار محجوز من برنامج تاني
    بيعدّيه بدل ما يوقع البرنامج)."""

    def __init__(self, hwnd, user32=None):
        self.hwnd = hwnd
        self._user32 = user32
        self.registered = []

    def _api(self):
        if self._user32 is not None:
            return self._user32
        import ctypes
        return ctypes.windll.user32

    def register(self):
        if not is_windows() and self._user32 is None:
            return []
        api = self._api()
        self.registered = []
        for hotkey_id, action, _label in HOTKEYS:
            ok = api.RegisterHotKey(
                self.hwnd, hotkey_id,
                _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT,
                _KEYS[hotkey_id])
            if ok:
                self.registered.append(action)
        return list(self.registered)

    def unregister(self):
        if not self.registered:
            return
        try:
            api = self._api()
            for hotkey_id, action, _label in HOTKEYS:
                if action in self.registered:
                    api.UnregisterHotKey(self.hwnd, hotkey_id)
        except Exception:
            pass
        self.registered = []


def action_for_hotkey_id(hotkey_id):
    for hid, action, _label in HOTKEYS:
        if hid == hotkey_id:
            return action
    return None
