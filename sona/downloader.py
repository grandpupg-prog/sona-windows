"""قسم التحميل: لينك (يوتيوب وغيره) -> ملف على الجهاز عبر yt-dlp.

من غير ffmpeg مضمّن (حجمه ضخم): بنختار صيغ أصلية ما تحتاجش دمج
ولا تحويل — فيديو MP4 progressive (صوت وصورة في ملف واحد) أو صوت
بصيغته الأصلية. لو ffmpeg موجود على جهاز المستخدم بنستخدمه اختيارياً
لدمج جودات أعلى أو تحويل الصوت MP3، والواجهة بتوضّح ده بصراحة.
"""
import os
import re
import shlex
import shutil

# أوامر yt-dlp الإضافية الممنوعة في حقل "أمر مخصص" (تنفيذ أوامر نظام).
_FORBIDDEN_ARGS = ("--exec", "--exec-before-download", "--external-downloader",
                   "--config-location", "--plugin-dirs", "--load-info-json",
                   "--batch-file", "-a", "--cookies-from-browser")


def ffmpeg_available():
    return shutil.which("ffmpeg") is not None


def _size(fmt):
    return fmt.get("filesize") or fmt.get("filesize_approx") or 0


def _label(fmt, kind):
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
        note = " (يحتاج ffmpeg للدمج)"
    return "%s %s%s%s" % (quality, ext, size_text, note)


def format_options(info, have_ffmpeg=False):
    """من معلومات yt-dlp يطلع اختيارات تحميل جاهزة للعرض.

    كل اختيار dict: id (قيمة format لـyt-dlp)، kind
    (video/audio/video_merge/mp3)، label عربي، ext، height، size،
    needs_ffmpeg. الترتيب: فيديو من الأعلى جودة، بعده صوت، وMP3
    في الآخر لو ffmpeg موجود.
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
            "size": _size(fmt), "needs_ffmpeg": False})

    # جودات أعلى منفصلة الصوت والصورة — بس لو ffmpeg موجود للدمج
    if have_ffmpeg and video_only and audio_only:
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
                "label": "🎬 فيديو " + _label(fmt, "video_merge"),
                "ext": "mp4", "height": height,
                "size": _size(fmt) + _size(best_audio),
                "needs_ffmpeg": True})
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
            "needs_ffmpeg": False})
    audio_opts.sort(key=lambda o: -(o["size"] or 0))
    options.extend(audio_opts)

    if have_ffmpeg and audio_only:
        options.append({
            "id": "bestaudio/best", "kind": "mp3",
            "label": "🎵 صوت MP3 (تحويل بـffmpeg)",
            "ext": "mp3", "height": 0, "size": 0, "needs_ffmpeg": True})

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
    subtitle_langs, extra_args (نص)، have_ffmpeg (bool)."""
    is_audio = choice["kind"] in ("audio", "mp3")
    folder = settings.get("audio_dir") if is_audio \
        else settings.get("video_dir")
    folder = folder or os.path.expanduser("~")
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


def fetch_info(url, ydl_factory=None):
    """معلومات الفيديو من غير تحميل: عنوان/قناة/مدة/صورة/صيغ."""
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
    """يحمّل ويرجع مسار الملف الناتج."""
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
