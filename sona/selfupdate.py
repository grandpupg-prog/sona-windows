"""تحديث نسخة الويندوز من جوه البرنامج بتحديث صغير (كود بس).

نفس فكرة National ID Shield Lite: بدل تنزيل EXE كامل (~70 ميجا)،
البرنامج بيجيب من الريبو update/version.json وupdate/code.b64
(حزمة zip فيها باكدج sona بس، عشرات الكيلوبايت)، يتحقق من SHA-256،
يفكها في updates/<version>، وعند إعادة التشغيل app.py بيحمّل الكود
الجديد قبل الكود المضمّن. لو الكود الجديد بايظ (استيراد فشل أو
البرنامج ما علّمش إنه فتح سليم)، بيرجع للنسخة اللي قبلها لوحده.

ملحوظة صريحة: أول قفزة للنسخة اللي فيها الميزة دي لازم تكون EXE
كامل مرة واحدة، وبعدها التحديثات صغيرة.
"""
import base64
import hashlib
import io
import json
import os
import shutil
import urllib.request
import zipfile

from . import VERSION, WINDOWS_REPO
from .library import default_data_dir
from .updater import is_newer

UPDATE_BASE_URL = ("https://raw.githubusercontent.com/%s/main/update/"
                   % WINDOWS_REPO)
VERSION_URL = UPDATE_BASE_URL + "version.json"
CODE_URL = UPDATE_BASE_URL + "code.b64"


class SelfUpdateError(Exception):
    """رسالة عربي جاهزة للعرض."""


def updates_dir(data_dir=None, download_root=""):
    """مكان التحديثات الصغيرة: فولدر التحميلات بره C لو متحدد،
    وإلا فولدر البيانات (الحجم عشرات الكيلوبايت بس)."""
    override = os.environ.get("SONA_WINDOWS_UPDATES")
    if override:
        return override
    if download_root:
        return os.path.join(download_root, "updates")
    return os.path.join(data_dir or default_data_dir(), "updates")


def _fetch(url, opener=None):
    open_url = opener or urllib.request.urlopen
    request = urllib.request.Request(
        url, headers={"User-Agent": "SonaWindows"})
    with open_url(request, timeout=30) as response:
        return response.read()


def check_for_update(current=VERSION, opener=None, version_url=VERSION_URL):
    """يرجع dict التحديث لو فيه أحدث، أو None. فشل النت = None صامت
    في الفحص التلقائي؛ الفحص اليدوي يمرر raise_on_error."""
    try:
        data = json.loads(_fetch(version_url, opener).decode("utf-8"))
    except Exception:
        return None
    version = str(data.get("version") or "")
    if not version or not is_newer(version, current):
        return None
    return {"version": version, "sha256": data.get("sha256") or "",
            "notes": data.get("notes") or "",
            "size": data.get("size") or 0}


def _validate_package(folder):
    """يتأكد إن الحزمة فيها باكدج sona سليم قابل للترجمة."""
    pkg = os.path.join(folder, "sona")
    if not os.path.isfile(os.path.join(pkg, "__init__.py")):
        raise SelfUpdateError("حزمة التحديث ناقصة (مفيش باكدج sona).")
    for base, _dirs, files in os.walk(pkg):
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(base, name)
                with open(path, "rb") as f:
                    source = f.read()
                try:
                    compile(source, path, "exec")
                except SyntaxError as exc:
                    raise SelfUpdateError(
                        "كود التحديث فيه غلطة (%s)، ما اتطبقش." % exc)


def download_and_stage(update, data_dir=None, download_root="",
                       opener=None, code_url=CODE_URL):
    """ينزّل الكود الصغير ويجهّزه للتفعيل عند إعادة التشغيل.
    يرجع مسار فولدر النسخة المجهّزة. أي فشل = رسالة عربي ومفيش
    تغيير على النسخة الشغالة."""
    version = update["version"]
    root = updates_dir(data_dir, download_root)
    staging = os.path.join(root, "_staging-" + version)
    target = os.path.join(root, version)
    try:
        raw = _fetch(code_url, opener)
        try:
            blob = base64.b64decode(raw)
        except Exception:
            raise SelfUpdateError("ملف التحديث مش مفهوم، جرّب تاني.")
        digest = hashlib.sha256(blob).hexdigest()
        expected = (update.get("sha256") or "").lower()
        if expected and digest != expected:
            raise SelfUpdateError(
                "التحديث وصل ناقص أو متغيّر (بصمة الملف مش مطابقة)، "
                "ما اتطبقش. جرّب تاني.")
        shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            for member in zf.namelist():
                # حماية من مسارات بره الفولدر
                dest = os.path.normpath(os.path.join(staging, member))
                if not dest.startswith(os.path.normpath(staging) + os.sep):
                    raise SelfUpdateError("حزمة التحديث فيها مسار غريب.")
            zf.extractall(staging)
        _validate_package(staging)
        shutil.rmtree(target, ignore_errors=True)
        os.replace(staging, target)
        # علامة: النسخة دي مستنية تفعيل، ولسه ما أثبتتش إنها بتفتح
        with open(os.path.join(root, "pending.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"version": version, "path": target}, f)
        save_download_root_pointer(download_root, data_dir)
        return target
    except SelfUpdateError:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise SelfUpdateError(
            "تنزيل التحديث الصغير فشل (%s). النسخة الحالية شغالة "
            "زي ما هي، جرّب تاني." % exc)


def pending_update(data_dir=None, download_root=""):
    root = updates_dir(data_dir, download_root)
    marker = os.path.join(root, "pending.json")
    try:
        with open(marker, encoding="utf-8") as f:
            data = json.load(f)
        if os.path.isdir(data.get("path") or ""):
            return data
    except Exception:
        pass
    return None


def active_update_path(data_dir=None, download_root=""):
    """مسار أحدث تحديث مفعّل وسليم، أو None للكود المضمّن.
    app.py بينادي دي قبل استيراد sona."""
    root = updates_dir(data_dir, download_root)
    marker = os.path.join(root, "active.json")
    try:
        with open(marker, encoding="utf-8") as f:
            data = json.load(f)
        path = data.get("path") or ""
        if os.path.isdir(os.path.join(path, "sona")):
            return path
    except Exception:
        pass
    return None


def activate_pending(data_dir=None, download_root=""):
    """يفعّل التحديث المجهّز (بيتنادى من app.py عند بدء التشغيل
    بعد إعادة التشغيل). يرجع مساره أو None."""
    pending = pending_update(data_dir, download_root)
    if not pending:
        return None
    root = updates_dir(data_dir, download_root)
    previous = active_update_path(data_dir, download_root)
    with open(os.path.join(root, "active.json"), "w",
              encoding="utf-8") as f:
        json.dump({"version": pending["version"], "path": pending["path"],
                   "previous": previous or "",
                   "boot_ok": False}, f)
    try:
        os.remove(os.path.join(root, "pending.json"))
    except OSError:
        pass
    return pending["path"]


def mark_boot_ok(data_dir=None, download_root=""):
    """الواجهة فتحت سليمة: نعلّم التحديث المفعّل إنه سليم."""
    root = updates_dir(data_dir, download_root)
    marker = os.path.join(root, "active.json")
    try:
        with open(marker, encoding="utf-8") as f:
            data = json.load(f)
        data["boot_ok"] = True
        with open(marker, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def rollback_if_boot_failed(data_dir=None, download_root=""):
    """لو آخر تشغيل بالتحديث الجديد ما علّمش boot_ok، نرجع للنسخة
    اللي قبلها (أو للكود المضمّن). يرجع True لو حصل تراجع.
    بيتنادى من app.py قبل تفعيل أي pending جديد."""
    root = updates_dir(data_dir, download_root)
    marker = os.path.join(root, "active.json")
    try:
        with open(marker, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return False
    if data.get("boot_ok"):
        return False
    previous = data.get("previous") or ""
    if previous and os.path.isdir(os.path.join(previous, "sona")):
        with open(marker, "w", encoding="utf-8") as f:
            json.dump({"version": "", "path": previous,
                       "previous": "", "boot_ok": True}, f)
    else:
        try:
            os.remove(marker)
        except OSError:
            pass
    return True


def _pointer_path(data_dir=None):
    return os.path.join(data_dir or default_data_dir(),
                        "updates-location.txt")


def save_download_root_pointer(download_root, data_dir=None):
    """app.py محتاج يعرف مكان التحديثات قبل ما يفتح قاعدة البيانات،
    فبنسيب مؤشر صغير في فولدر البيانات."""
    if not download_root:
        return
    try:
        os.makedirs(data_dir or default_data_dir(), exist_ok=True)
        with open(_pointer_path(data_dir), "w", encoding="utf-8") as f:
            f.write(download_root)
    except OSError:
        pass


def read_download_root_pointer(data_dir=None):
    try:
        with open(_pointer_path(data_dir), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""
