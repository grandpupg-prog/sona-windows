"""قسم التحميل: لينك (يوتيوب وغيره) -> ملف على الجهاز عبر yt-dlp.

يوتيوب بقى DASH: الصورة والصوت ملفين منفصلين، والفيديو بجوداته
محتاج دمج بـffmpeg (اتأكدنا تجريبياً: العميل الافتراضي بيرجع صفر
صيغة progressive). عشان كده:
- خيارات جودات الفيديو بالدمج وMP3 بتظهر دايماً، ومكتوب عليها لو
  أداة الدمج لسه مش موجودة؛ اختيارها بينزّل ffmpeg مرة واحدة الأول.
- ffmpeg مش مضمّن في الـEXE (حجمه ضخم)، بيتنزّل عند أول استخدام من
  gyan.dev (نسخة essentials الرسمية المعروفة، حوالي 37 ميجا مضغوطة)
  وبيتحفظ في فولدر بيانات البرنامج، فالبرنامج نفسه يفضل خفيف.
- فيديو 360p MP4 جاهز من غير دمج بييجي من عميل android_vr كاحتياطي
  لما الصيغ ما فيهاش progressive، فالفيديو موجود دايماً حتى قبل
  تنزيل أداة الدمج.
"""
import os
import re
import shlex
import shutil
import subprocess
import urllib.request

from .library import default_data_dir

# أوامر yt-dlp الإضافية الممنوعة في حقل "أمر مخصص" (تنفيذ أوامر نظام).
_FORBIDDEN_ARGS = ("--exec", "--exec-before-download", "--external-downloader",
                   "--config-location", "--plugin-dirs", "--load-info-json",
                   "--batch-file", "-a", "--cookies-from-browser")

# مصدر ffmpeg: نسخة essentials الثابتة من gyan.dev (البيلدات الرسمية
# المعروفة لويندوز). اللينك ده دايماً بيشاور على أحدث إصدار مستقر،
# والحجم المضغوط حوالي 37 ميجا (اتقاس 2026-12-22: 36,671,021 بايت).
# اخترناه بدل BtbN لأن zip بتاعهم فوق 200 ميجا.
FFMPEG_DOWNLOAD_URL = "https://www.gyan.dev/ffmpeg/builds/" \
                      "ffmpeg-release-essentials.7z"
FFMPEG_DOWNLOAD_SIZE_MB = 37
FFMPEG_SOURCE_NAME = "gyan.dev (essentials)"


class FfmpegDownloadError(Exception):
    """فشل تنزيل/تجهيز أداة الدمج — الرسالة عربي جاهزة للعرض."""


def local_ffmpeg_dir(data_dir=None, ffmpeg_dir=None):
    """فولدر ffmpeg المحلي. الأولوية لمسار التحميل المختار بره C
    (ffmpeg_dir، زي D:\\SonaDownloads\\ffmpeg) عشان الأداة ما تاخدش
    مساحة من C، وبعده فولدر بيانات البرنامج كاحتياطي/توافق قديم."""
    if ffmpeg_dir:
        return ffmpeg_dir
    return os.path.join(data_dir or default_data_dir(), "ffmpeg")


def local_ffmpeg_path(data_dir=None, ffmpeg_dir=None):
    """مسار ffmpeg اللي نزّلناه قبل كده، أو None. بيدوّر في مسار
    التحميل المختار الأول، وبعده مكان البيانات القديم عشان اللي
    نزّل الأداة قبل كده ما ينزّلهاش تاني."""
    folders = [local_ffmpeg_dir(data_dir, ffmpeg_dir)]
    legacy = os.path.join(data_dir or default_data_dir(), "ffmpeg")
    if legacy not in folders:
        folders.append(legacy)
    for folder in folders:
        found = _ffmpeg_in(folder)
        if found:
            return found
    return None


def _ffmpeg_in(folder):
    for candidate in (os.path.join(folder, "ffmpeg.exe"),
                      os.path.join(folder, "bin", "ffmpeg.exe"),
                      os.path.join(folder, "ffmpeg"),
                      os.path.join(folder, "bin", "ffmpeg")):
        if os.path.isfile(candidate):
            return candidate
    return None


def ffmpeg_path(data_dir=None, ffmpeg_dir=None):
    """أحسن ffmpeg متاح: اللي نزّلناه في مسار التحميل الأول (معروف
    ومجرّب)، وبعده اللي على الجهاز في الـPATH. None لو مفيش."""
    return local_ffmpeg_path(data_dir, ffmpeg_dir) or \
        shutil.which("ffmpeg")


def ffmpeg_available(data_dir=None, ffmpeg_dir=None):
    return ffmpeg_path(data_dir, ffmpeg_dir) is not None


def verify_ffmpeg(path, runner=None):
    """يتأكد إن الملف ffmpeg شغال فعلاً (ffmpeg -version)."""
    if not path or not os.path.isfile(path):
        return False
    run = runner or subprocess.run
    try:
        result = run([path, "-version"], capture_output=True,
                     text=True, timeout=20)
    except Exception:
        return False
    output = (getattr(result, "stdout", "") or "") + \
        (getattr(result, "stderr", "") or "")
    return getattr(result, "returncode", 1) == 0 and \
        "ffmpeg version" in output.lower()


def _extract_archive(archive_path, dest_dir, runner=None):
    """يفك أرشيف .7z: بأداة tar المدمجة في ويندوز 10/11، ولو فشلت
    بمكتبة py7zr لو متاحة. بيرمي FfmpegDownloadError برسالة واضحة."""
    os.makedirs(dest_dir, exist_ok=True)
    run = runner or subprocess.run
    tar = shutil.which("tar")
    if tar:
        try:
            result = run([tar, "-xf", archive_path, "-C", dest_dir],
                         capture_output=True, text=True, timeout=300)
            if getattr(result, "returncode", 1) == 0:
                return
        except Exception:
            pass
    try:
        import py7zr
    except Exception:
        raise FfmpegDownloadError(
            "نزّلت أداة الدمج بس معرفتش أفك ضغطها على جهازك. "
            "جرّب تاني، أو ثبّت ffmpeg بنفسك من gyan.dev "
            "والبرنامج هيشوفه لوحده.")
    try:
        with py7zr.SevenZipFile(archive_path, mode="r") as archive:
            archive.extractall(path=dest_dir)
    except Exception as exc:
        raise FfmpegDownloadError(
            "نزّلت أداة الدمج بس فك ضغطها فشل (%s). جرّب تاني." % exc)


def download_ffmpeg(progress_hook=None, data_dir=None, opener=None,
                    extract_fn=None, runner=None, verify=True,
                    ffmpeg_dir=None):
    """ينزّل ffmpeg مرة واحدة لفولدر بيانات البرنامج ويرجع مساره.

    progress_hook(pct, text) اختياري للواجهة. أي فشل بيرمي
    FfmpegDownloadError برسالة عربي، والبرنامج يفضل شغال بالصوت
    والفيديو 360. opener/extract_fn/runner للحقن في الاختبارات."""
    folder = local_ffmpeg_dir(data_dir, ffmpeg_dir)
    os.makedirs(folder, exist_ok=True)
    archive_path = os.path.join(folder, "ffmpeg-download.7z.part")
    extract_dir = os.path.join(folder, "_extract")
    open_url = opener or urllib.request.urlopen

    def report(pct, text):
        if progress_hook:
            progress_hook(pct, text)

    try:
        report(0, "بنزّل أداة الدمج ffmpeg من %s (حوالي %d ميجا، "
                  "مرة واحدة بس)…" % (FFMPEG_SOURCE_NAME,
                                       FFMPEG_DOWNLOAD_SIZE_MB))
        request = urllib.request.Request(
            FFMPEG_DOWNLOAD_URL, headers={"User-Agent": "SonaWindows"})
        downloaded = 0
        total = 0
        with open_url(request, timeout=60) as response:
            headers = getattr(response, "headers", {}) or {}
            try:
                total = int(headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0
            with open(archive_path, "wb") as out:
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        report(min(95, downloaded * 95 // total),
                               "بنزّل أداة الدمج… %.1f من %.1f ميجا"
                               % (downloaded / 1048576.0,
                                  total / 1048576.0))
        if downloaded < 1024 * 1024:
            raise FfmpegDownloadError(
                "تنزيل أداة الدمج وقف بدري (وصل %d بايت بس). "
                "اتأكد من النت وجرّب تاني." % downloaded)
        if total and downloaded != total:
            raise FfmpegDownloadError(
                "تنزيل أداة الدمج ناقص (وصل %.1f من %.1f ميجا). "
                "جرّب تاني." % (downloaded / 1048576.0,
                                 total / 1048576.0))
        report(96, "خلص التنزيل، بفك الضغط وبجهّز الأداة…")
        shutil.rmtree(extract_dir, ignore_errors=True)
        (extract_fn or _extract_archive)(archive_path, extract_dir)
        found = None
        for base, _dirs, files in os.walk(extract_dir):
            for name in files:
                if name.lower() in ("ffmpeg.exe", "ffmpeg"):
                    found = os.path.join(base, name)
                    break
            if found:
                break
        if not found:
            raise FfmpegDownloadError(
                "نزّلت أداة الدمج وفكيتها بس ملقيتش ffmpeg جواها. "
                "جرّب تاني بعد شوية.")
        target = os.path.join(folder, os.path.basename(found))
        shutil.copyfile(found, target)
        # ffprobe جنبه مفيد لـyt-dlp في بعض الحالات
        probe = os.path.join(os.path.dirname(found),
                             "ffprobe" + os.path.splitext(found)[1])
        if os.path.isfile(probe):
            shutil.copyfile(probe, os.path.join(
                folder, os.path.basename(probe)))
        if verify and not verify_ffmpeg(target, runner=runner):
            try:
                os.remove(target)
            except OSError:
                pass
            raise FfmpegDownloadError(
                "أداة الدمج نزلت بس ما اشتغلتش على جهازك. "
                "جرّب تاني، ولو فضلت كده ثبّت ffmpeg بنفسك من "
                "gyan.dev والبرنامج هيشوفه لوحده.")
        report(100, "✅ أداة الدمج جاهزة، جودات الفيديو العالية "
                    "وMP3 بقوا متاحين.")
        return target
    except FfmpegDownloadError:
        raise
    except Exception as exc:
        raise FfmpegDownloadError(
            "تنزيل أداة الدمج فشل (%s). اتأكد من النت وجرّب تاني — "
            "لحد ما تنزل، الصوت والفيديو 360 شغالين عادي." % exc)
    finally:
        for junk in (archive_path,):
            try:
                if os.path.isfile(junk):
                    os.remove(junk)
            except OSError:
                pass
        shutil.rmtree(extract_dir, ignore_errors=True)


def _size(fmt):
    return fmt.get("filesize") or fmt.get("filesize_approx") or 0


def _label(fmt, kind, have_ffmpeg=True):
    ext = (fmt.get("ext") or "?").upper()
    if kind == "audio":
        abr = fmt.get("abr") or fmt.get("tbr") or 0
        quality = ("%d kbps" % round(abr)) if abr else "صوت"
    else:
        height = fmt.get("height") or 0
        quality = ("%dp" % height) if height else (fmt.get("format_note") or "فيديو")
    size = _size(fmt)
    size_text = (" — %.1f م.ب" % (size / 1048576.0)) if size else ""
    note = ""
    if kind == "video_merge":
        note = " (دمج بـffmpeg)" if have_ffmpeg else \
            " (محتاج أداة الدمج ffmpeg — هتنزّل مرة واحدة)"
    return "%s %s%s%s" % (quality, ext, size_text, note)


def format_options(info, have_ffmpeg=False):
    """من معلومات yt-dlp يطلع اختيارات تحميل جاهزة للعرض.

    كل اختيار dict: id (قيمة format لـyt-dlp)، kind
    (video/audio/video_merge/mp3)، label عربي، ext، height، size،
    needs_ffmpeg، وclient لو الصيغة جاية من عميل احتياطي (android_vr).
    الترتيب: فيديو من الأعلى جودة، بعده صوت، وMP3 في الآخر.
    خيارات الدمج وMP3 بتظهر دايماً حتى لو ffmpeg مش موجود لسه —
    مكتوب عليها إنها محتاجة أداة الدمج، واختيارها بينزّلها الأول —
    بدل ما تختفي في صمت والمستخدم يشوف صوت بس.
    """
    formats = [f for f in (info.get("formats") or []) if f.get("url")]
    progressive, audio_only, video_only = [], [], []
    for fmt in formats:
        has_video = (fmt.get("vcodec") or "none") != "none"
        has_audio = (fmt.get("acodec") or "none") != "none"
        if has_video and has_audio:
            progressive.append(fmt)
        elif has_audio:
            audio_only.append(fmt)
        elif has_video:
            video_only.append(fmt)

    options = []
    # فيديو progressive: الأفضل لكل ارتفاع، MP4 مفضّل
    by_height = {}
    for fmt in progressive:
        height = fmt.get("height") or 0
        key = height
        rank = (1 if fmt.get("ext") == "mp4" else 0, fmt.get("tbr") or 0)
        if key not in by_height or rank > by_height[key][0]:
            by_height[key] = (rank, fmt)
    for height in sorted(by_height, reverse=True):
        fmt = by_height[height][1]
        options.append({
            "id": str(fmt["format_id"]), "kind": "video",
            "label": "🎬 فيديو " + _label(fmt, "video"),
            "ext": fmt.get("ext") or "mp4", "height": height,
            "size": _size(fmt), "needs_ffmpeg": False,
            "client": fmt.get("_fallback_client") or ""})

    # جودات منفصلة الصوت والصورة محتاجة دمج — بتظهر دايماً،
    # والليبل بيقول لو أداة الدمج لسه هتنزّل
    if video_only and audio_only:
        best_audio = max(audio_only, key=lambda f: f.get("abr") or 0)
        seen_heights = {o["height"] for o in options}
        by_height = {}
        for fmt in video_only:
            height = fmt.get("height") or 0
            if height in seen_heights:
                continue
            rank = (1 if fmt.get("ext") == "mp4" else 0, fmt.get("tbr") or 0)
            if height not in by_height or rank > by_height[height][0]:
                by_height[height] = (rank, fmt)
        for height in sorted(by_height, reverse=True):
            fmt = by_height[height][1]
            options.append({
                "id": "%s+%s" % (fmt["format_id"], best_audio["format_id"]),
                "kind": "video_merge",
                "label": "🎬 فيديو " + _label(fmt, "video_merge",
                                              have_ffmpeg=have_ffmpeg),
                "ext": "mp4", "height": height,
                "size": _size(fmt) + _size(best_audio),
                "needs_ffmpeg": True, "client": ""})
        options.sort(key=lambda o: -(o["height"] or 0))

    # صوت بس بصيغته الأصلية: الأفضل لكل صيغة
    by_ext = {}
    for fmt in audio_only:
        ext = fmt.get("ext") or "m4a"
        rank = fmt.get("abr") or fmt.get("tbr") or 0
        if ext not in by_ext or rank > by_ext[ext][0]:
            by_ext[ext] = (rank, fmt)
    audio_opts = []
    for ext, (_rank, fmt) in by_ext.items():
        audio_opts.append({
            "id": str(fmt["format_id"]), "kind": "audio",
            "label": "🎵 صوت بس " + _label(fmt, "audio"),
            "ext": ext, "height": 0, "size": _size(fmt),
            "needs_ffmpeg": False, "client": ""})
    audio_opts.sort(key=lambda o: -(o["size"] or 0))
    options.extend(audio_opts)

    if audio_only:
        options.append({
            "id": "bestaudio/best", "kind": "mp3",
            "label": "🎵 صوت MP3 (تحويل بـffmpeg)" if have_ffmpeg else
                     "🎵 صوت MP3 (محتاج أداة الدمج ffmpeg — "
                     "هتنزّل مرة واحدة)",
            "ext": "mp3", "height": 0, "size": 0, "needs_ffmpeg": True,
            "client": ""})

    if not options and info.get("url"):
        # لينك مباشر لملف واحد من غير قائمة صيغ
        options.append({"id": "best", "kind": "video",
                        "label": "⬇ تحميل الملف زي ما هو",
                        "ext": info.get("ext") or "", "height": 0,
                        "size": _size(info), "needs_ffmpeg": False})
    return options


def parse_extra_args(text):
    """يحوّل حقل «أمر مخصص» لقائمة وسائط yt-dlp آمنة.
    بيرمي ValueError لو فيه وسيط ممنوع."""
    if not text or not text.strip():
        return []
    try:
        args = shlex.split(text)
    except ValueError as exc:
        raise ValueError("الأمر المخصص مش مفهوم: %s" % exc)
    for arg in args:
        name = arg.split("=", 1)[0]
        if name in _FORBIDDEN_ARGS:
            raise ValueError("الوسيط %s مش مسموح لأسباب أمان" % name)
    return args


def build_ydl_opts(choice, settings, progress_hook=None):
    """إعدادات yt-dlp لاختيار معين. settings مفاتيحها:
    video_dir, audio_dir, rate_limit_kbps, proxy, subtitles (bool),
    subtitle_langs, extra_args (نص)، ffmpeg_location (مسار
    ffmpeg المحلي أو فولدره، عشان yt-dlp يلاقيه حتى لو مش في الـPATH)."""
    is_audio = choice["kind"] in ("audio", "mp3")
    folder = settings.get("audio_dir") if is_audio \
        else settings.get("video_dir")
    if not folder:
        # مفيش تحميل صامت على C ولا على فولدر البيت: الواجهة لازم
        # تكون حددت مسار (قرص غير C أو اختيار المستخدم) قبل التحميل.
        raise ValueError(
            "مسار التحميل مش متحدد. اختار فولدر التحميل الأول "
            "(يفضّل بره قرص C) من قسم التنزيلات أو الإعدادات.")
    os.makedirs(folder, exist_ok=True)
    opts = {
        "format": choice["id"],
        "outtmpl": os.path.join(folder, "%(title).150s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "windowsfilenames": True,
        "restrictfilenames": False,
    }
    if progress_hook:
        opts["progress_hooks"] = [progress_hook]
    if settings.get("ffmpeg_location"):
        opts["ffmpeg_location"] = settings["ffmpeg_location"]
    if choice.get("client"):
        # الصيغة دي جاية من عميل احتياطي (android_vr لليوتيوب 360p)،
        # لازم نطلبها بنفس العميل وإلا yt-dlp مش هيلاقيها
        opts["extractor_args"] = {
            "youtube": {"player_client": [choice["client"]]}}
    rate = settings.get("rate_limit_kbps") or 0
    if rate:
        opts["ratelimit"] = int(rate) * 1024
    if settings.get("proxy"):
        opts["proxy"] = settings["proxy"]
    if settings.get("subtitles"):
        langs = settings.get("subtitle_langs") or "ar,en"
        opts["writesubtitles"] = True
        opts["writeautomaticsub"] = True
        opts["subtitleslangs"] = [s.strip() for s in langs.split(",")
                                  if s.strip()]
        opts["subtitlesformat"] = "srt/best"
    if choice["kind"] == "mp3":
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio", "preferredcodec": "mp3",
            "preferredquality": "192"}]
    elif choice["kind"] == "video_merge":
        opts["merge_output_format"] = "mp4"
    extra = parse_extra_args(settings.get("extra_args") or "")
    if extra:
        opts["_extra_args"] = extra
    return opts


def _apply_extra_args(opts):
    """yt-dlp كمكتبة ما بياخدش وسائط CLI مباشرة؛ بنترجم الشائع منها
    لمفاتيح إعدادات، والباقي بيترفض بوضوح بدل ما يتجاهل بصمت."""
    extra = opts.pop("_extra_args", [])
    i = 0
    while i < len(extra):
        arg = extra[i]
        def value():
            nonlocal i
            if "=" in arg:
                return arg.split("=", 1)[1]
            i += 1
            if i >= len(extra):
                raise ValueError("الوسيط %s محتاج قيمة" % arg)
            return extra[i]
        name = arg.split("=", 1)[0]
        if name in ("--limit-rate", "-r"):
            raw = value().upper()
            mult = 1
            if raw.endswith("K"):
                mult, raw = 1024, raw[:-1]
            elif raw.endswith("M"):
                mult, raw = 1048576, raw[:-1]
            opts["ratelimit"] = int(float(raw) * mult)
        elif name == "--proxy":
            opts["proxy"] = value()
        elif name in ("--write-subs", "--write-auto-subs"):
            opts["writesubtitles"] = True
            opts["writeautomaticsub"] = True
        elif name == "--sub-langs":
            opts["subtitleslangs"] = value().split(",")
        elif name == "--no-playlist":
            opts["noplaylist"] = True
        elif name == "--yes-playlist":
            opts["noplaylist"] = False
        elif name in ("--retries", "-R"):
            opts["retries"] = int(value())
        else:
            raise ValueError(
                "الوسيط %s مش مدعوم في نسخة الويندوز دي" % name)
        i += 1
    return opts


def _default_ydl_factory(opts):
    from yt_dlp import YoutubeDL
    return YoutubeDL(opts)


def _is_youtube(url, info):
    extractor = (info.get("extractor_key") or info.get("extractor")
                 or "").lower()
    if extractor.startswith("youtube"):
        return True
    host = re.sub(r"^https?://(www\.|m\.)?", "", url or "").lower()
    return host.startswith(("youtube.com/", "youtu.be/",
                            "youtube-nocookie.com/"))


def _has_progressive(formats):
    return any((f.get("vcodec") or "none") != "none"
               and (f.get("acodec") or "none") != "none" and f.get("url")
               for f in formats or [])


def fetch_info(url, ydl_factory=None):
    """معلومات الفيديو من غير تحميل: عنوان/قناة/مدة/صورة/صيغ.

    لو يوتيوب والصيغ ما فيهاش progressive (صوت+صورة في ملف واحد،
    وده الطبيعي دلوقتي مع DASH)، بنجيب كمان صيغة 360p MP4 الجاهزة
    من عميل android_vr عشان الفيديو يبقى متاح فوراً من غير دمج.
    العميل الإضافي ليوتيوب بس، وفشله صامت (الصوت والدمج موجودين)."""
    factory = ydl_factory or _default_ydl_factory
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
            "skip_download": True}
    with factory(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if info.get("_type") == "playlist":
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            raise ValueError("اللينك ده قائمة فاضية أو مش متاحة")
        info = entries[0]
    formats = list(info.get("formats") or [])
    if _is_youtube(url, info) and formats and \
            not _has_progressive(formats):
        try:
            fallback_opts = dict(opts)
            fallback_opts["extractor_args"] = {
                "youtube": {"player_client": ["android_vr"]}}
            with factory(fallback_opts) as ydl:
                extra = ydl.extract_info(url, download=False)
            known = {(str(f.get("format_id")), f.get("height"),
                      f.get("ext")) for f in formats}
            for fmt in extra.get("formats") or []:
                key = (str(fmt.get("format_id")), fmt.get("height"),
                       fmt.get("ext"))
                if key in known:
                    continue
                if (fmt.get("vcodec") or "none") != "none" and \
                        (fmt.get("acodec") or "none") != "none" and \
                        fmt.get("url"):
                    fmt = dict(fmt)
                    fmt["_fallback_client"] = "android_vr"
                    formats.append(fmt)
                    known.add(key)
        except Exception:
            pass  # الاحتياطي اختياري، الأساسي وصل خلاص
    info = dict(info)
    info["formats"] = formats
    return {
        "id": info.get("id") or "",
        "title": info.get("title") or "من غير عنوان",
        "channel": info.get("channel") or info.get("uploader") or "",
        "duration": info.get("duration") or 0,
        "thumbnail": info.get("thumbnail") or "",
        "webpage_url": info.get("webpage_url") or url,
        "extractor": info.get("extractor_key") or info.get("extractor") or "",
        "formats": info.get("formats") or [],
        "url": info.get("url") or "",
        "ext": info.get("ext") or "",
        "filesize": info.get("filesize") or info.get("filesize_approx") or 0,
    }


def download(url, choice, settings, progress_hook=None, ydl_factory=None):
    """يحمّل ويرجع مسار الملف الناتج.

    فيديو 360 الاحتياطي (android_vr) ممكن يوتيوب يرفضه بـ403 على
    بعض الاتصالات (اتأكدنا من IP مركز بيانات): لو فشل وأداة الدمج
    موجودة، بنعيد المحاولة تلقائياً بصيغة دمج بنفس الجودة."""
    try:
        return _download_once(url, choice, settings, progress_hook,
                              ydl_factory)
    except Exception:
        have_ffmpeg = bool(settings.get("ffmpeg_location")) or \
            shutil.which("ffmpeg")
        if choice.get("client") == "android_vr" and have_ffmpeg:
            height = int(choice.get("height") or 360)
            retry = dict(choice, kind="video_merge", client="",
                         id="bv*[height<=%d]+ba/b[height<=%d]"
                            % (height, height))
            return _download_once(url, retry, settings, progress_hook,
                                  ydl_factory)
        raise


def _download_once(url, choice, settings, progress_hook=None,
                   ydl_factory=None):
    factory = ydl_factory or _default_ydl_factory
    opts = _apply_extra_args(build_ydl_opts(choice, settings, progress_hook))
    with factory(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info.get("_type") == "playlist":
            entries = [e for e in (info.get("entries") or []) if e]
            info = entries[0] if entries else info
        path = None
        requested = info.get("requested_downloads") or []
        if requested:
            path = requested[0].get("filepath")
        if not path:
            path = ydl.prepare_filename(info)
            if choice["kind"] == "mp3":
                path = os.path.splitext(path)[0] + ".mp3"
            elif choice["kind"] == "video_merge":
                path = os.path.splitext(path)[0] + ".mp4"
    if not path or not os.path.isfile(path):
        raise IOError("التحميل خلص بس الملف مش موجود: %s" % path)
    return path


def channel_latest(channel_url, limit=5, ydl_factory=None):
    """أحدث فيديوهات قناة (للقنوات المتابَعة) من غير تحميل."""
    factory = ydl_factory or _default_ydl_factory
    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "extract_flat": True, "playlistend": int(limit)}
    with factory(opts) as ydl:
        info = ydl.extract_info(channel_url, download=False)
    out = []
    for entry in (info.get("entries") or []):
        if not entry:
            continue
        url = entry.get("url") or entry.get("webpage_url") or ""
        if url and not url.startswith("http"):
            url = "https://www.youtube.com/watch?v=" + url
        out.append({"id": entry.get("id") or "", "title":
                    entry.get("title") or "", "url": url})
    return out


_URL_RE = re.compile(r"https?://[^\s]+")


def extract_url(text):
    """يلقط أول لينك من نص ملصوق (ممكن يكون حواليه كلام)."""
    match = _URL_RE.search(text or "")
    return match.group(0).rstrip(").,") if match else (text or "").strip()


def extract_urls(text):
    """كل اللينكات من نص ملصوق (كذا لينك لقائمة الانتظار)."""
    urls = []
    for match in _URL_RE.finditer(text or ""):
        url = match.group(0).rstrip(").,")
        if url not in urls:
            urls.append(url)
    return urls


def is_playlist_url(url):
    text = (url or "").lower()
    return "list=" in text or "/playlist" in text


def fetch_playlist(url, ydl_factory=None, limit=200):
    """عناصر بلاي ليست (يوتيوب أو غيره) من غير تحميل:
    [{'url','title','channel'}]. لو اللينك فيديو واحد يرجع عنصر واحد."""
    factory = ydl_factory or _default_ydl_factory
    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "extract_flat": True, "playlistend": int(limit)}
    with factory(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    entries = [e for e in (info.get("entries") or []) if e] \
        if info.get("_type") == "playlist" or info.get("entries") else []
    if not entries:
        return [{"url": info.get("webpage_url") or url,
                 "title": info.get("title") or "",
                 "channel": info.get("channel") or
                 info.get("uploader") or ""}]
    out = []
    for entry in entries:
        entry_url = entry.get("url") or entry.get("webpage_url") or ""
        if entry_url and not entry_url.startswith("http"):
            entry_url = "https://www.youtube.com/watch?v=" + entry_url
        if entry_url:
            out.append({"url": entry_url,
                        "title": entry.get("title") or "",
                        "channel": entry.get("channel") or
                        entry.get("uploader") or
                        info.get("channel") or ""})
    return out


def choose_option(options, preference):
    """يختار صيغة من خيارات فيديو حسب تفضيل قائمة الانتظار:
    preference = {'kind': 'audio'|'video'|'mp3', 'height': رقم اختياري}.
    للفيديو: أقرب جودة مطلوبة أو الأعلى المتاحة (دمج أو 360)."""
    if not options:
        return None
    preference = preference or {}
    kind = preference.get("kind") or "video"
    if kind == "audio":
        audio = [o for o in options if o["kind"] == "audio"]
        return audio[0] if audio else options[0]
    if kind == "mp3":
        mp3 = [o for o in options if o["kind"] == "mp3"]
        if mp3:
            return mp3[0]
        audio = [o for o in options if o["kind"] == "audio"]
        return audio[0] if audio else options[0]
    videos = [o for o in options
              if o["kind"] in ("video", "video_merge")]
    if not videos:
        return options[0]
    wanted = int(preference.get("height") or 0)
    if wanted:
        at_or_below = [o for o in videos if (o["height"] or 0) <= wanted]
        if at_or_below:
            return max(at_or_below, key=lambda o: o["height"] or 0)
    return max(videos, key=lambda o: o["height"] or 0)


class DownloadQueue:
    """قائمة انتظار تحميلات: كذا لينك أو بلاي ليست كاملة،
    بتتنفذ واحد ورا التاني. المنطق نقي وقابل للاختبار، والواجهة
    بتشغّل العمال وبتحدّث الحالة."""

    def __init__(self):
        self.jobs = []  # {url,title,channel,preference,status,path,error}

    def add(self, url, preference=None, title="", channel=""):
        job = {"url": url, "title": title, "channel": channel,
               "preference": preference or {"kind": "video"},
               "status": "waiting", "path": "", "error": ""}
        self.jobs.append(job)
        return job

    def add_many(self, items, preference=None):
        return [self.add(item["url"], preference,
                         item.get("title", ""), item.get("channel", ""))
                for item in items]

    def next_waiting(self):
        for job in self.jobs:
            if job["status"] == "waiting":
                return job
        return None

    def counts(self):
        out = {"waiting": 0, "downloading": 0, "done": 0, "failed": 0}
        for job in self.jobs:
            out[job["status"]] = out.get(job["status"], 0) + 1
        return out

    def clear_finished(self):
        self.jobs = [j for j in self.jobs
                     if j["status"] in ("waiting", "downloading")]
