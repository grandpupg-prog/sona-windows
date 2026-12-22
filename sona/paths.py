"""مسارات التحميل: مش على قرص C افتراضياً.

joe طلب صراحة إن التحميلات وأداة ffmpeg ما تاخدش مساحة من C.
المنطق هنا نقي وقابل للاختبار بمحاكاة قائمة أقراص:

- على ويندوز: نكتشف الأقراص الموجودة (D: وE:...) ونختار أول قرص
  غير C فيه مساحة كافية، ونعمل جواه SonaDownloads/Video وAudio
  وأداة الدمج في SonaDownloads/ffmpeg.
- لو مفيش غير C: ما بنحمّلش في صمت على C — النتيجة needs_choice
  والواجهة تطلب من المستخدم يختار فولدر أول مرة وتحفظ اختياره.
- لو المستخدم اختار مسارات بنفسه قبل كده، اختياره يفضل زي ما هو.
- بره ويندوز (لينكس للتجربة): ~/SonaDownloads.
"""
import ntpath
import os
import shutil
import string
import sys

DOWNLOAD_ROOT_NAME = "SonaDownloads"
# أقل مساحة فاضية نقبلها على قرص عشان نختاره تلقائياً (500 ميجا:
# فيديو أو اتنين وأداة الدمج من غير ما القرص يخنق).
MIN_FREE_BYTES = 500 * 1024 * 1024


def is_windows(system=None):
    return (system or sys.platform).startswith("win")


def drive_letter(path):
    """حرف القرص من مسار ويندوز ('D:\\\\x' -> 'D') أو None."""
    if not path:
        return None
    text = str(path).strip()
    if len(text) >= 2 and text[1] == ":" and text[0].isalpha():
        return text[0].upper()
    return None


def is_on_c_drive(path):
    return drive_letter(path) == "C"


def list_windows_drives():
    """الأقراص الموجودة فعلاً على ويندوز: [{'root','free','writable'}]."""
    drives = []
    for letter in string.ascii_uppercase:
        root = letter + ":\\"
        if not os.path.isdir(root):
            continue
        try:
            free = shutil.disk_usage(root).free
        except OSError:
            free = 0
        drives.append({"root": root, "letter": letter, "free": free,
                       "writable": os.access(root, os.W_OK)})
    return drives


def _normalize_drives(drives):
    """يقبل قائمة أقراص بصيغ مختلفة (dicts أو نصوص) للمحاكاة."""
    out = []
    for drive in drives or []:
        if isinstance(drive, dict):
            root = drive.get("root") or ""
            free = drive.get("free")
            writable = drive.get("writable", True)
        else:
            root, free, writable = str(drive), None, True
        letter = drive_letter(root) or (
            root.strip().rstrip(":\\/").upper()[:1] or None)
        if not letter:
            continue
        if not root:
            root = letter + ":\\"
        out.append({"root": root, "letter": letter,
                    "free": MIN_FREE_BYTES if free is None else free,
                    "writable": bool(writable)})
    return sorted(out, key=lambda d: d["letter"])


def choose_download_drive(drives, min_free=MIN_FREE_BYTES):
    """أول قرص غير C قابل للكتابة وفيه مساحة، أو None لو مفيش."""
    for drive in _normalize_drives(drives):
        if drive["letter"] == "C":
            continue
        if not drive["writable"]:
            continue
        if (drive["free"] or 0) < min_free:
            continue
        return drive
    return None


def dirs_under_root(root):
    """مسارات التحميل تحت جذر مختار (SonaDownloads أو فولدر المستخدم)."""
    return {
        "root": root,
        "video_dir": os.path.join(root, "Video"),
        "audio_dir": os.path.join(root, "Audio"),
        "ffmpeg_dir": os.path.join(root, "ffmpeg"),
        "needs_choice": False,
        "auto": False,
    }


def resolve_download_dirs(saved_video="", saved_audio="",
                          saved_ffmpeg="", drives=None, system=None,
                          home=None):
    """يحدد مسارات التحميل النهائية.

    أولوية: اختيار المستخدم المحفوظ > قرص غير C تلقائياً >
    needs_choice (الواجهة تطلب اختيار، ومفيش تحميل صامت على C).
    بره ويندوز الافتراضي ~/SonaDownloads.
    """
    saved_video = (saved_video or "").strip()
    saved_audio = (saved_audio or "").strip()
    saved_ffmpeg = (saved_ffmpeg or "").strip()
    if saved_video or saved_audio:
        # اختيار المستخدم يفضل زي ما هو حتى لو على C — هو اللي اختار.
        chosen = saved_video or saved_audio
        # مسارات ويندوز لازم تتفهم حتى لو الاختبار شغال على لينكس
        root = ntpath.dirname(chosen) if drive_letter(chosen) \
            else os.path.dirname(chosen)
        return {
            "root": root,
            "video_dir": saved_video or os.path.join(root, "Video"),
            "audio_dir": saved_audio or os.path.join(root, "Audio"),
            "ffmpeg_dir": saved_ffmpeg or (
                ntpath.join(root, "ffmpeg") if drive_letter(root)
                else os.path.join(root, "ffmpeg")),
            "needs_choice": False,
            "auto": False,
        }
    if not is_windows(system):
        root = os.path.join(home or os.path.expanduser("~"),
                            DOWNLOAD_ROOT_NAME)
        result = dirs_under_root(root)
        result["auto"] = True
        if saved_ffmpeg:
            result["ffmpeg_dir"] = saved_ffmpeg
        return result
    drive = choose_download_drive(
        list_windows_drives() if drives is None else drives)
    if drive is None:
        return {"root": "", "video_dir": "", "audio_dir": "",
                "ffmpeg_dir": saved_ffmpeg, "needs_choice": True,
                "auto": False}
    root = os.path.join(drive["root"], DOWNLOAD_ROOT_NAME)
    result = dirs_under_root(root)
    result["auto"] = True
    if saved_ffmpeg:
        result["ffmpeg_dir"] = saved_ffmpeg
    return result
