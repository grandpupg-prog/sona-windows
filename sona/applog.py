"""سجل أخطاء البرنامج: أي استثناء غير متوقع يتكتب في ملف log
في فولدر بيانات البرنامج بدل ما البرنامج يقفل في صمت، والواجهة
تعرض رسالة عربي للمستخدم. الملف ده ما بيرميش استثناءات أبداً —
لو الكتابة فشلت، البرنامج يكمل عادي."""
import datetime
import os
import sys
import threading
import traceback

from .library import default_data_dir

LOG_NAME = "sona-windows.log"
_MAX_BYTES = 1024 * 1024  # 1 ميجا، بعدها بنقص القديم


def log_path(data_dir=None):
    return os.path.join(data_dir or default_data_dir(), LOG_NAME)


def log_exception(exc_type, exc, tb, data_dir=None, context=""):
    """يكتب الاستثناء في ملف اللوج ويرجع مساره، أو None لو فشل."""
    try:
        path = log_path(data_dir)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        text = "\n[%s] %s\n%s" % (
            stamp, context or "خطأ غير متوقع",
            "".join(traceback.format_exception(exc_type, exc, tb)))
        if os.path.isfile(path) and os.path.getsize(path) > _MAX_BYTES:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                old = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(old[-_MAX_BYTES // 2:])
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
        return path
    except Exception:
        return None


def log_message(message, data_dir=None):
    """سطر معلوماتي في اللوج (مش خطأ)."""
    try:
        path = log_path(data_dir)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (stamp, message))
        return path
    except Exception:
        return None


_installed = False


def install_excepthook(data_dir=None, on_error=None):
    """يركّب معالج أخطاء عام: يكتب في اللوج وينادي on_error(message,
    log_path) عشان الواجهة تعرض رسالة عربي. بيرجع المعالج الأصلي."""
    global _installed
    original = sys.excepthook
    if _installed:
        return original
    _installed = True
    state = {"showing": False}

    def hook(exc_type, exc, tb):
        path = log_exception(exc_type, exc, tb, data_dir=data_dir)
        if on_error is not None and not state["showing"]:
            state["showing"] = True
            try:
                on_error(str(exc) or exc_type.__name__, path)
            except Exception:
                pass
            finally:
                state["showing"] = False

    sys.excepthook = hook

    def thread_hook(args):
        hook(args.exc_type, args.exc_value, args.exc_traceback)

    threading.excepthook = thread_hook
    return original
