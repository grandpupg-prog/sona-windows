"""اختبارات Sona Windows الأساسية — بتولّد ملفات صوت تجريبية بنفسها.

التشغيل: python tests/test_core.py
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sona import UPSTREAM_BASELINE, m3u, updater  # noqa: E402
from sona.library import Library, cached_cover, dominant_color, read_tags  # noqa: E402
from sona.queue import PlayQueue  # noqa: E402

PASSED = 0
FAILED = []


def check(name, cond):
    global PASSED
    if cond:
        PASSED += 1
        print("PASS", name)
    else:
        FAILED.append(name)
        print("FAIL", name)


def make_wav(path, freq, seconds):
    import math
    import struct
    import wave
    rate = 22050
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate)))
            for i in range(rate * seconds))
        w.writeframes(frames)


def make_fixtures(root):
    music = os.path.join(root, "music")
    os.makedirs(os.path.join(music, "sub"))
    # غلاف أحمر صغير
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (120, 120), (220, 30, 40)).save(buf, "PNG")
    cover = buf.getvalue()

    specs = [
        ("أغنية عربي.mp3", 440, {
            "title": "أغنية عربي", "artist": "فنان عربي", "album": "ألبوم أول",
            "genre": "طرب", "track": "1", "lyrics": "سطر أول\nسطر تاني"}),
        ("english.mp3", 660, {
            "title": "English Song", "artist": "Some Artist",
            "album": "First Album", "genre": "Pop", "track": "2"}),
        (os.path.join("sub", "third.mp3"), 880, {
            "title": "Third", "artist": "Some Artist",
            "album": "First Album", "genre": "Pop", "track": "3"}),
    ]
    from mutagen.id3 import APIC, ID3, TALB, TCON, TIT2, TPE1, TRCK, USLT
    paths = []
    have_ffmpeg = shutil.which("ffmpeg") is not None
    for name, freq, tags in specs:
        if not have_ffmpeg:
            # من غير ffmpeg (زي GitHub Actions على ويندوز) نولّد WAV
            # بنفس التاجز؛ الاختبارات بتقيس القراءة مش صيغة الملف.
            name = name[:-4] + ".wav"
        path = os.path.join(music, name)
        if have_ffmpeg:
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                 "-i", "sine=frequency=%d:duration=2" % freq,
                 "-codec:a", "libmp3lame", path], check=True)
            id3 = ID3(path)
        else:
            make_wav(path, freq, 2)
            from mutagen.wave import WAVE
            audio = WAVE(path)
            audio.add_tags()
            id3 = audio.tags
        id3["TIT2"] = TIT2(encoding=3, text=tags["title"])
        id3["TPE1"] = TPE1(encoding=3, text=tags["artist"])
        id3["TALB"] = TALB(encoding=3, text=tags["album"])
        id3["TCON"] = TCON(encoding=3, text=tags["genre"])
        id3["TRCK"] = TRCK(encoding=3, text=tags["track"])
        if tags.get("lyrics"):
            id3["USLT::ara"] = USLT(encoding=3, lang="ara", desc="",
                                    text=tags["lyrics"])
        id3["APIC"] = APIC(encoding=3, mime="image/png", type=3,
                           desc="cover", data=cover)
        if have_ffmpeg:
            id3.save(path)
        else:
            audio.save()
        paths.append(os.path.abspath(path))

    wav = os.path.join(music, "tone.wav")
    if have_ffmpeg:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", "sine=frequency=330:duration=1", wav], check=True)
    else:
        make_wav(wav, 330, 1)

    with open(os.path.join(music, "broken.mp3"), "w", encoding="utf-8") as f:
        f.write("ده مش ملف صوت أصلاً")

    return music, paths, os.path.abspath(wav)


def test_library(root):
    music, paths, wav = make_fixtures(root)
    data = os.path.join(root, "data")
    library = Library(data_dir=data)
    result = library.scan_folders([music])
    check("scan added 4 audio files", result["added"] == 4)
    check("broken file in errors, scan continued",
          len(result["errors"]) == 1 and "broken" in result["errors"][0])
    arabic = library.track(paths[0])
    check("arabic tags read", arabic["title"] == "أغنية عربي"
          and arabic["artist"] == "فنان عربي"
          and arabic["album"] == "ألبوم أول"
          and arabic["genre"] == "طرب" and arabic["track_no"] == 1)
    check("duration read", arabic["duration"] > 1.5)
    check("no lyrics feature in track data", "lyrics" not in arabic)
    check("artists group", dict(library.groups("artist")).get(
        "Some Artist") == 2)
    check("album tracks", len(library.tracks_where(
        "album", "First Album")) == 2)
    check("folder group includes subfolder",
          len(library.groups("folder")) == 2)

    cover = cached_cover(data, paths[0])
    check("cover extracted + cached", bool(cover) and len(cover) > 100)
    r, g, b = dominant_color(cover)
    check("dominant color is reddish", r > 150 and r > g and r > b)

    # مفضلة وسجل استماع
    library.set_favorite(paths[0], True)
    library.record_play(paths[1])
    library.record_play(paths[1])
    library.record_play(paths[2])
    check("favorites", [t["path"] for t in library.favorites()] == [paths[0]])
    check("recent order", library.recent()[0]["path"] == paths[2])
    check("top played", library.top_played()[0]["path"] == paths[1])

    # بلاي ليست + M3U رايح جاي
    pid = library.create_playlist("قائمتي")
    added = library.add_to_playlist(pid, paths)
    check("playlist add", added == 3)
    check("playlist duplicate ignored",
          library.add_to_playlist(pid, [paths[0]]) == 0)
    library.move_in_playlist(pid, paths[2], -1)
    check("playlist manual order",
          library.playlist_paths(pid) == [paths[0], paths[2], paths[1]])
    m3u_path = os.path.join(root, "export.m3u8")
    m3u.export_m3u(library.playlist_tracks(pid), m3u_path)
    imported = m3u.import_m3u(m3u_path)
    check("m3u roundtrip", imported == [paths[0], paths[2], paths[1]])

    # إعادة فحص: ملف اتحذف يتشال، والباقي ما يتكررش
    os.remove(wav)
    result2 = library.scan_folders([music])
    check("rescan removes deleted", result2["removed"] == 1
          and result2["added"] == 0)
    check("library count after rescan", len(library.all_tracks()) == 3)

    # إعدادات
    library.set_setting("folders", [music])
    check("settings roundtrip", library.get_setting("folders") == [music])
    library.close()
    return music, paths



def test_queue():
    q = PlayQueue()
    q.set_queue(["a", "b", "c"], 0)
    check("queue current", q.current() == "a")
    check("queue next", q.next() == "b")
    check("queue previous", q.previous() == "a")
    q.repeat = "off"
    q.set_queue(["a", "b"], 1)
    check("auto next stops at end (repeat off)", q.next(auto=True) is None)
    q.repeat = "all"
    check("auto next wraps (repeat all)", q.next(auto=True) == "a")
    q.repeat = "one"
    check("auto next repeats one", q.next(auto=True) == "a")
    q.repeat = "stop_after"
    check("stop after current", q.next(auto=True) is None)
    q.repeat = "off"
    q.set_queue(["a", "b", "c"], 0)
    q.play_next("x")
    check("play next inserts after current",
          q.ordered_paths() == ["a", "x", "b", "c"] and q.next() == "x")
    q.remove_at(0)
    check("queue remove", q.ordered_paths() == ["x", "b", "c"]
          and q.current() == "x")
    q.move(2, -1)
    check("queue move", q.ordered_paths() == ["x", "c", "b"])
    q.set_shuffle(True)
    check("shuffle keeps current first",
          q.ordered_paths()[0] == q.current()
          and sorted(q.ordered_paths()) == ["b", "c", "x"])


def test_updater():
    check("version parse", updater.parse_version("v1.12.5") == (1, 12, 5))
    check("1.12.6 newer than 1.12.5",
          updater.is_newer("1.12.6", "1.12.5"))
    check("1.13.0 newer than 1.12.9",
          updater.is_newer("1.13.0", "1.12.9"))
    check("same version not newer",
          not updater.is_newer("1.12.5", "1.12.5"))
    check("beta older than stable",
          updater.compare_versions("1.13.0-beta.1", "1.13.0") < 0)
    releases = [
        {"tag_name": "v1.13.0-beta.1", "prerelease": True,
         "html_url": "u-beta"},
        {"tag_name": "v1.12.6", "prerelease": False, "html_url": "u-126"},
        {"tag_name": "v1.12.5", "prerelease": False, "html_url": "u-125"},
        {"tag_name": "v1.14.0", "prerelease": False, "draft": True,
         "html_url": "u-draft"},
    ]
    picked = updater.pick_latest_stable(releases)
    check("pick latest stable skips beta+draft",
          picked["version"] == "1.12.6" and picked["url"] == "u-126")

    def fake_fetch(url):
        if url.endswith("/releases/latest"):
            return releases[1]
        return releases

    note = updater.check_upstream(fetch=fake_fetch, baseline="1.12.5")
    check("upstream notice when newer",
          note and note["version"] == "1.12.6" and note["kind"] == "upstream")
    check("snoozed version silences notice",
          updater.check_upstream(fetch=fake_fetch, baseline="1.12.5",
                                 snoozed_version="1.12.6") is None)
    check("no notice when baseline current",
          updater.check_upstream(fetch=fake_fetch, baseline="1.12.6") is None)

    def dead_fetch(url):
        raise OSError("no network")

    check("network failure is silent",
          updater.check_upstream(fetch=dead_fetch) is None
          and updater.check_windows_release(fetch=dead_fetch) is None)

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "upstream.json"), encoding="utf-8") as f:
        config = json.load(f)
    check("upstream.json baseline matches code",
          config["baseline"] == UPSTREAM_BASELINE
          and config["upstream_repo"] == "LhacenMed/Sona")

def test_downloader(root):
    from sona import downloader
    info = {"title": "فيديو", "formats": [
        {"format_id": "18", "ext": "mp4", "height": 360, "vcodec": "avc",
         "acodec": "mp4a", "url": "u18", "filesize": 10 * 1048576},
        {"format_id": "22", "ext": "mp4", "height": 720, "vcodec": "avc",
         "acodec": "mp4a", "url": "u22", "filesize": 35 * 1048576},
        {"format_id": "137", "ext": "mp4", "height": 1080, "vcodec": "avc",
         "acodec": "none", "url": "u137", "filesize": 80 * 1048576},
        {"format_id": "140", "ext": "m4a", "vcodec": "none",
         "acodec": "mp4a", "abr": 128, "url": "u140",
         "filesize": 3 * 1048576},
        {"format_id": "251", "ext": "webm", "vcodec": "none",
         "acodec": "opus", "abr": 160, "url": "u251",
         "filesize": 4 * 1048576},
    ]}
    opts = downloader.format_options(info, have_ffmpeg=False)
    kinds = [o["kind"] for o in opts]
    check("downloader progressive mp4 offered without ffmpeg",
          any(o["id"] == "22" and o["height"] == 720 for o in opts))
    check("downloader merge+mp3 shown before ffmpeg, labelled as needing it",
          any(o["kind"] == "video_merge" and o["height"] == 1080
              and o["needs_ffmpeg"] and "أداة الدمج" in o["label"]
              for o in opts)
          and any(o["kind"] == "mp3" and o["needs_ffmpeg"]
                  and "أداة الدمج" in o["label"] for o in opts))
    check("downloader audio native formats offered",
          {o["ext"] for o in opts if o["kind"] == "audio"} == {"m4a", "webm"})
    opts_ff = downloader.format_options(info, have_ffmpeg=True)
    check("downloader merge+mp3 ready labels with ffmpeg",
          any(o["kind"] == "video_merge" and o["height"] == 1080
              and "هتنزّل" not in o["label"] for o in opts_ff)
          and any(o["kind"] == "mp3" and "هتنزّل" not in o["label"]
                  for o in opts_ff))

    settings = {"video_dir": os.path.join(root, "vids"),
                "audio_dir": os.path.join(root, "songs"),
                "rate_limit_kbps": 500, "proxy": "socks5://127.0.0.1:1080",
                "subtitles": True, "subtitle_langs": "ar,en",
                "extra_args": "--retries 3"}
    ydl_opts = downloader._apply_extra_args(
        downloader.build_ydl_opts(opts[0], settings))
    check("downloader opts folders/rate/proxy/subs/extra",
          ydl_opts["outtmpl"].startswith(settings["video_dir"])
          and ydl_opts["ratelimit"] == 500 * 1024
          and ydl_opts["proxy"].startswith("socks5")
          and ydl_opts["subtitleslangs"] == ["ar", "en"]
          and ydl_opts["retries"] == 3)
    audio_opts = downloader.build_ydl_opts(
        [o for o in opts if o["kind"] == "audio"][0], settings)
    check("downloader audio goes to audio folder",
          audio_opts["outtmpl"].startswith(settings["audio_dir"]))
    try:
        downloader.parse_extra_args("--exec rm")
        forbidden = False
    except ValueError:
        forbidden = True
    check("downloader forbidden extra arg rejected", forbidden)
    check("downloader extract url from pasted text",
          downloader.extract_url("شوف ده https://youtu.be/abc حلو")
          == "https://youtu.be/abc")

    # تحميل محاكى من غير نت: factory بيرجع ملف حقيقي
    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def extract_info(self, url, download=True):
            if not download:
                return {"id": "x1", "title": "أغنية تجريبية",
                        "channel": "قناة", "duration": 200,
                        "thumbnail": "", "webpage_url": url,
                        "formats": info["formats"]}
            folder = os.path.dirname(self.opts["outtmpl"])
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "أغنية تجريبية.m4a")
            with open(path, "wb") as f:
                f.write(b"fake-audio")
            return {"title": "أغنية تجريبية",
                    "requested_downloads": [{"filepath": path}]}
    fetched = downloader.fetch_info("https://youtu.be/x1",
                                    ydl_factory=FakeYDL)
    check("downloader fetch info mocked",
          fetched["title"] == "أغنية تجريبية"
          and fetched["channel"] == "قناة")
    audio_choice = [o for o in opts if o["kind"] == "audio"][0]
    path = downloader.download("https://youtu.be/x1", audio_choice,
                               settings, ydl_factory=FakeYDL)
    check("downloader download mocked file exists", os.path.isfile(path))


def test_library_extras(root, music, paths):
    from sona import backup as backup_mod
    data = os.path.join(root, "data2")
    library = Library(data_dir=data)
    library.scan_folders([music])
    # استبعاد فولدر
    sub = os.path.join(music, "sub")
    result = library.scan_folders([music], excluded=[sub])
    check("excluded folder tracks removed",
          result["removed"] == 1
          and all("sub" not in t["path"] for t in library.all_tracks()))
    library.scan_folders([music])

    # سجل تنزيلات وقنوات
    library.add_download({"url": "https://youtu.be/x", "title": "فيديو",
                          "channel": "EduScope", "kind": "video",
                          "quality": "720p MP4", "ext": "mp4",
                          "size": 35 * 1048576, "path": paths[0]})
    check("download history stored",
          len(library.downloads()) == 1
          and library.downloads()[0]["channel"] == "EduScope")
    library.add_channel("قناتي", "https://youtube.com/@chan")
    channels = library.followed_channels()
    library.set_channel_last_video(channels[0]["id"], "vid9")
    check("followed channel stored",
          library.followed_channels()[0]["last_video_id"] == "vid9")

    # تعديل تاجز
    updated = library.update_track_tags(paths[1], {
        "title": "عنوان جديد", "artist": "فنان جديد", "album": "ألبوم",
        "genre": "روك", "year": "2020", "track_no": "7"})
    reread = library.track(paths[1])
    check("tag edit written to file and library",
          updated["title"] == "عنوان جديد"
          and reread["artist"] == "فنان جديد"
          and reread["year"] == 2020 and reread["track_no"] == 7)

    # بلاي ليست من فولدر
    pid = library.playlist_from_folder(music, "من الفولدر")
    check("playlist from folder", len(library.playlist_paths(pid)) >= 2)

    # نسخ احتياطي رايح جاي
    library.set_favorite(paths[0], True)
    library.record_play(paths[0])
    library.set_setting("theme", "light")
    backup_path = os.path.join(root, "backup.zip")
    backup_mod.export_backup(library, backup_path)
    other = Library(data_dir=os.path.join(root, "data3"))
    other.scan_folders([music])
    summary = backup_mod.import_backup(other, backup_path)
    check("backup roundtrip playlists/favorites/settings/downloads",
          summary["playlists"] >= 1 and summary["favorites"] == 1
          and other.get_setting("theme") == "light"
          and len(other.downloads()) == 1
          and len(other.followed_channels()) == 1)
    check("backup schedule due logic",
          backup_mod.backup_due(other) is False)
    other.set_setting("backup_schedule", "daily")
    other.set_setting("last_backup_at", 0)
    check("backup daily due when never backed up",
          backup_mod.backup_due(other) is True)

    # تعديل التاجز ما يمسحش كلمات موجودة أصلاً في الملف
    library.update_track_tags(paths[0], {
        "title": "أغنية عربي", "artist": "فنان عربي",
        "album": "ألبوم أول", "genre": "طرب", "year": "",
        "track_no": "1"})
    from mutagen import File as MutagenFile
    tags = MutagenFile(paths[0]).tags
    check("existing embedded lyrics untouched by tag edit",
          any(str(k).startswith("USLT") for k in tags.keys()))
    library.close()
    other.close()


def test_ffmpeg_and_fallback(root):
    """تصليح 1.1.1: يوتيوب DASH من غير progressive — خيارات الدمج
    ظاهرة قبل ffmpeg، فيديو 360 احتياطي من android_vr، تنزيل أداة
    الدمج مرة واحدة، وسجل أخطاء. كله بمحاكاة من غير نت."""
    from sona import applog, downloader

    dash = {"title": "فيديو DASH", "extractor_key": "Youtube", "formats": [
        {"format_id": "137", "ext": "mp4", "height": 1080, "vcodec": "avc",
         "acodec": "none", "url": "u137", "filesize": 80 * 1048576},
        {"format_id": "136", "ext": "mp4", "height": 720, "vcodec": "avc",
         "acodec": "none", "url": "u136", "filesize": 40 * 1048576},
        {"format_id": "140", "ext": "m4a", "vcodec": "none",
         "acodec": "mp4a", "abr": 128, "url": "u140",
         "filesize": 3 * 1048576},
    ]}
    opts = downloader.format_options(dash, have_ffmpeg=False)
    check("dash-only: merge qualities shown before ffmpeg download",
          [o["height"] for o in opts if o["kind"] == "video_merge"]
          == [1080, 720]
          and all(o["needs_ffmpeg"] for o in opts
                  if o["kind"] in ("video_merge", "mp3")))
    check("dash-only: audio still offered without ffmpeg",
          any(o["kind"] == "audio" and not o["needs_ffmpeg"]
              for o in opts))

    # جلب معلومات يوتيوب من غير progressive -> عميل android_vr الاحتياطي
    calls = []

    class DashYDL:
        def __init__(self, opts):
            self.opts = opts
            calls.append(opts)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def extract_info(self, url, download=True):
            client = ((self.opts.get("extractor_args") or {})
                      .get("youtube") or {}).get("player_client")
            if client == ["android_vr"]:
                return {"formats": [
                    {"format_id": "18", "ext": "mp4", "height": 360,
                     "vcodec": "avc", "acodec": "mp4a", "url": "u18",
                     "filesize": 12 * 1048576}]}
            return {"id": "d1", "title": "فيديو DASH", "channel": "قناة",
                    "duration": 300, "thumbnail": "", "webpage_url": url,
                    "extractor_key": "Youtube",
                    "formats": dash["formats"]}

    fetched = downloader.fetch_info("https://youtu.be/d1",
                                    ydl_factory=DashYDL)
    check("youtube dash fetch also asks android_vr fallback",
          len(calls) == 2
          and any(f.get("format_id") == "18" for f in fetched["formats"]))
    opts2 = downloader.format_options(fetched, have_ffmpeg=False)
    fallback = [o for o in opts2 if o["kind"] == "video"]
    check("360p progressive fallback offered without ffmpeg",
          len(fallback) == 1 and fallback[0]["height"] == 360
          and fallback[0]["ext"] == "mp4"
          and not fallback[0]["needs_ffmpeg"]
          and fallback[0]["client"] == "android_vr")
    ydl_opts = downloader.build_ydl_opts(
        fallback[0], {"video_dir": os.path.join(root, "v360")})
    check("fallback download requests same android_vr client",
          ydl_opts["extractor_args"]["youtube"]["player_client"]
          == ["android_vr"])

    # 360 الاحتياطي فشل (403) وffmpeg موجود -> إعادة كدمج تلقائياً
    attempts = []

    class FlakyYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=True):
            attempts.append(self.opts.get("format"))
            if len(attempts) == 1:
                raise OSError("HTTP Error 403: Forbidden")
            out = os.path.join(root, "v360", "retry.mp4")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as fh:
                fh.write(b"x" * 100)
            return {"requested_downloads": [{"filepath": out}]}

        def prepare_filename(self, info):
            return os.path.join(root, "v360", "retry.mp4")

    retry_path = downloader.download(
        "https://youtu.be/x", fallback[0],
        {"video_dir": os.path.join(root, "v360"),
         "ffmpeg_location": "/fake/ffmpeg"},
        ydl_factory=FlakyYDL)
    check("360 fallback failure retries as merge when ffmpeg ready",
          len(attempts) == 2 and "bv*" in attempts[1]
          and os.path.isfile(retry_path))

    # موقع غير يوتيوب: مفيش عميل إضافي
    calls.clear()

    class OtherYDL(DashYDL):
        def extract_info(self, url, download=True):
            return {"id": "o1", "title": "موقع تاني", "channel": "",
                    "duration": 10, "thumbnail": "", "webpage_url": url,
                    "extractor_key": "Generic",
                    "formats": dash["formats"]}

    downloader.fetch_info("https://example.com/video", ydl_factory=OtherYDL)
    check("non-youtube fetch does not use android_vr", len(calls) == 1)

    # اكتشاف ffmpeg المحلي جوه بيانات البرنامج
    data = os.path.join(root, "appdata")
    ff_dir = downloader.local_ffmpeg_dir(data)
    os.makedirs(ff_dir, exist_ok=True)
    check("local ffmpeg missing before download",
          downloader.local_ffmpeg_path(data) is None)
    dummy = os.path.join(ff_dir, "ffmpeg.exe")
    with open(dummy, "wb") as f:
        f.write(b"fake")
    check("local ffmpeg discovered in app data",
          downloader.local_ffmpeg_path(data) == dummy
          and downloader.ffmpeg_path(data) == dummy
          and downloader.ffmpeg_available(data))

    # تنزيل أداة الدمج بمحاكاة: نت وفك ضغط وتشغيل -version
    class FakeResponse:
        headers = {"Content-Length": str(2 * 1048576)}
        def __init__(self):
            self.left = 2 * 1048576
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self, n):
            take = min(n, self.left)
            self.left -= take
            return b"x" * take

    def fake_extract(archive, dest):
        bin_dir = os.path.join(dest, "ffmpeg-9.1-essentials_build", "bin")
        os.makedirs(bin_dir, exist_ok=True)
        for name in ("ffmpeg.exe", "ffprobe.exe"):
            with open(os.path.join(bin_dir, name), "wb") as f:
                f.write(b"fake-exe")

    class FakeResult:
        returncode = 0
        stdout = "ffmpeg version 9.1 Copyright"
        stderr = ""

    progress = []
    data2 = os.path.join(root, "appdata2")
    path = downloader.download_ffmpeg(
        progress_hook=lambda pct, text: progress.append(pct),
        data_dir=data2, opener=lambda req, timeout=0: FakeResponse(),
        extract_fn=fake_extract, runner=lambda *a, **k: FakeResult())
    check("ffmpeg download mocked installs and verifies",
          os.path.isfile(path)
          and path == os.path.join(downloader.local_ffmpeg_dir(data2),
                                   "ffmpeg.exe")
          and os.path.isfile(os.path.join(os.path.dirname(path),
                                          "ffprobe.exe"))
          and progress and progress[-1] == 100
          and downloader.ffmpeg_available(data2))

    # فشل تنزيل الأداة: رسالة عربي واضحة ومفيش ملف نص كمّل
    def dead_opener(req, timeout=0):
        raise OSError("no network")

    data3 = os.path.join(root, "appdata3")
    try:
        downloader.download_ffmpeg(data_dir=data3, opener=dead_opener)
        failed_clean = False
    except downloader.FfmpegDownloadError as exc:
        failed_clean = "أداة الدمج" in str(exc) and "360" in str(exc)
    check("ffmpeg download failure is clear Arabic, nothing half-installed",
          failed_clean and downloader.local_ffmpeg_path(data3) is None)

    # سجل الأخطاء
    try:
        raise RuntimeError("كراش تجريبي")
    except RuntimeError:
        import sys as _sys
        log_file = applog.log_exception(*_sys.exc_info(), data_dir=data)
    with open(log_file, encoding="utf-8") as f:
        log_text = f.read()
    check("error log written with traceback",
          "كراش تجريبي" in log_text and "RuntimeError" in log_text)


def test_paths_and_themes(root):
    """1.1.2: التحميل مش على C افتراضياً، المسار ظاهر، وثيمات."""
    from sona import downloader, paths, themes

    gb = 1024 * 1024 * 1024
    drives = [
        {"root": "C:\\", "free": 50 * gb, "writable": True},
        {"root": "D:\\", "free": 20 * gb, "writable": True},
        {"root": "E:\\", "free": 90 * gb, "writable": True},
    ]
    result = paths.resolve_download_dirs(drives=drives, system="win32")
    check("download dirs auto-pick first non-C drive (D)",
          result["root"] == os.path.join("D:\\", "SonaDownloads")
          and result["video_dir"].endswith(os.path.join("SonaDownloads", "Video"))
          and result["audio_dir"].endswith(os.path.join("SonaDownloads", "Audio"))
          and result["ffmpeg_dir"].endswith(os.path.join("SonaDownloads", "ffmpeg"))
          and not result["needs_choice"]
          and not paths.is_on_c_drive(result["video_dir"]))

    low = [dict(drives[0]),
           {"root": "D:\\", "free": 10 * 1024 * 1024, "writable": True},
           dict(drives[2])]
    result = paths.resolve_download_dirs(drives=low, system="win32")
    check("download dirs skip nearly-full D, pick E",
          paths.drive_letter(result["root"]) == "E")

    readonly = [dict(drives[0]),
                {"root": "D:\\", "free": 20 * gb, "writable": False}]
    result = paths.resolve_download_dirs(drives=readonly, system="win32")
    check("only C usable -> needs_choice, no silent C download",
          result["needs_choice"] and result["video_dir"] == ""
          and result["audio_dir"] == "")

    result = paths.resolve_download_dirs(
        saved_video="F:\\MyVideos", saved_audio="F:\\MyMusic",
        drives=drives, system="win32")
    check("user-chosen download dirs are respected as-is",
          result["video_dir"] == "F:\\MyVideos"
          and result["audio_dir"] == "F:\\MyMusic"
          and result["ffmpeg_dir"] == "F:\\ffmpeg"
          and not result["needs_choice"])

    # مفيش فولدر محدد = خطأ واضح، مش تحميل صامت على البيت/C
    try:
        downloader.build_ydl_opts(
            {"id": "18", "kind": "video"}, {"video_dir": ""})
        no_silent = False
    except ValueError as exc:
        no_silent = "مسار التحميل" in str(exc)
    check("download without a chosen folder is refused clearly", no_silent)

    # ffmpeg في مسار التحميل المختار بيتلقى قبل مكان البيانات القديم
    dl_root = os.path.join(root, "SonaDownloads")
    ff_dir = os.path.join(dl_root, "ffmpeg")
    os.makedirs(ff_dir, exist_ok=True)
    dummy = os.path.join(ff_dir, "ffmpeg.exe")
    with open(dummy, "wb") as f:
        f.write(b"fake")
    data = os.path.join(root, "appdata-paths")
    check("ffmpeg discovered in chosen download folder (off C)",
          downloader.local_ffmpeg_path(data, ff_dir) == dummy
          and downloader.ffmpeg_available(data, ff_dir))

    # الثيمات: كلها كاملة ومتناسقة، والقديم بيتحول
    keys = {"label", "bg", "panel", "card", "text", "muted", "line",
            "accent"}
    check("six themes, all complete palettes",
          len(themes.THEMES) == 6
          and all(keys <= set(t) for t in themes.THEMES.values())
          and len(themes.theme_choices()) == 6)
    check("legacy dark theme name migrates to dark_blue",
          themes.normalize_theme("dark") == "dark_blue"
          and themes.normalize_theme("purple") == "purple"
          and themes.normalize_theme("nope") == themes.DEFAULT_THEME)

    def luminance(hex_color):
        rgb = [int(hex_color[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
        return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]

    check("every theme text contrasts with its background",
          all(abs(luminance(t["text"]) - luminance(t["bg"])) > 0.45
              for t in themes.THEMES.values()))


def test_v120_features(root, music, paths):
    """1.2.0: تحديث صغير، قائمة انتظار، بلاي ليست ذكية، مكررات،
    إحصائيات، اختصارات عامة، استيراد بلاي ليست يوتيوب بمحاكاة."""
    import base64
    import hashlib
    import io
    import zipfile

    from sona import downloader, hotkeys, selfupdate
    from sona.library import Library

    # --- تحديث صغير بمحاكاة كاملة ---
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("sona/__init__.py", 'VERSION = "9.9.9"\n')
        zf.writestr("sona/ui.py", "# new ui\n")
    blob = buffer.getvalue()
    meta = {"version": "9.9.9",
            "sha256": hashlib.sha256(blob).hexdigest(),
            "size": len(blob), "notes": "تجريبي"}

    class FakeResp:
        def __init__(self, data):
            self.data = data
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return self.data

    def fake_opener(request, timeout=0):
        url = request.full_url
        if url.endswith("version.json"):
            return FakeResp(json.dumps(meta).encode("utf-8"))
        return FakeResp(base64.encodebytes(blob))

    update = selfupdate.check_for_update(
        current="1.2.0", opener=fake_opener)
    check("self-update check finds newer small update",
          update and update["version"] == "9.9.9")
    check("self-update check silent when current",
          selfupdate.check_for_update(current="9.9.9",
                                      opener=fake_opener) is None)
    data = os.path.join(root, "appdata-update")
    dl_root = os.path.join(root, "D-sim", "SonaDownloads")
    staged = selfupdate.download_and_stage(
        update, data_dir=data, download_root=dl_root,
        opener=fake_opener)
    check("self-update staged off C with verified sha256",
          os.path.isfile(os.path.join(staged, "sona", "__init__.py"))
          and staged.startswith(dl_root)
          and selfupdate.pending_update(data, dl_root)["version"] == "9.9.9")
    activated = selfupdate.activate_pending(data, dl_root)
    check("self-update activates on restart",
          activated == staged
          and selfupdate.active_update_path(data, dl_root) == staged)
    # فتح فشل (مفيش boot_ok) -> تراجع للكود المضمّن
    rolled = selfupdate.rollback_if_boot_failed(data, dl_root)
    check("self-update rolls back when boot not marked ok",
          rolled and selfupdate.active_update_path(data, dl_root) is None)
    # بصمة غلط = رفض
    bad = dict(update, sha256="0" * 64)
    try:
        selfupdate.download_and_stage(bad, data_dir=data,
                                      download_root=dl_root,
                                      opener=fake_opener)
        rejected = False
    except selfupdate.SelfUpdateError:
        rejected = True
    check("self-update rejects bad sha256", rejected)

    # --- قائمة انتظار + بلاي ليست يوتيوب بمحاكاة ---
    urls = downloader.extract_urls(
        "شوف https://youtu.be/aaa و https://youtu.be/bbb. تمام")
    check("queue extracts multiple links", len(urls) == 2)
    check("playlist url detected",
          downloader.is_playlist_url(
              "https://youtube.com/playlist?list=PL123")
          and not downloader.is_playlist_url("https://youtu.be/aaa"))

    class PlaylistYDL:
        def __init__(self, opts):
            self.opts = opts
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def extract_info(self, url, download=True):
            return {"_type": "playlist", "channel": "قناة", "entries": [
                {"id": "v1", "title": "أغنية 1", "url": "v1"},
                {"id": "v2", "title": "أغنية 2",
                 "url": "https://youtu.be/v2"},
                None]}

    items = downloader.fetch_playlist(
        "https://youtube.com/playlist?list=PL123",
        ydl_factory=PlaylistYDL)
    check("youtube playlist import mocked",
          len(items) == 2
          and items[0]["url"] == "https://www.youtube.com/watch?v=v1"
          and items[1]["title"] == "أغنية 2")
    queue = downloader.DownloadQueue()
    queue.add_many(items, {"kind": "audio"})
    queue.add("https://youtu.be/zzz", {"kind": "video", "height": 720})
    first = queue.next_waiting()
    first["status"] = "done"
    check("download queue order and counts",
          queue.next_waiting()["title"] == "أغنية 2"
          and queue.counts() == {"waiting": 2, "downloading": 0,
                                 "done": 1, "failed": 0})
    queue.clear_finished()
    check("download queue clears finished", len(queue.jobs) == 2)

    options = [
        {"id": "137", "kind": "video_merge", "height": 1080},
        {"id": "136", "kind": "video_merge", "height": 720},
        {"id": "18", "kind": "video", "height": 360},
        {"id": "140", "kind": "audio", "height": 0},
    ]
    check("queue preference picks closest video quality",
          downloader.choose_option(
              options, {"kind": "video", "height": 720})["id"] == "136"
          and downloader.choose_option(
              options, {"kind": "audio"})["id"] == "140"
          and downloader.choose_option(
              options, {"kind": "video"})["id"] == "137")

    # --- ذكية / مكررات / إحصائيات على مكتبة حقيقية ---
    library = Library(data_dir=os.path.join(root, "data-v120"))
    library.scan_folders([music])
    # اختبار التاجز اللي قبلنا غيّر بيانات english؛ نرجّعها
    library.update_track_tags(paths[1], {
        "title": "English Song", "artist": "Some Artist",
        "album": "First Album", "genre": "Pop", "track_no": "2"})
    import time as _time
    now = _time.time()
    library.record_play(paths[1], when=now)
    library.record_play(paths[1], when=now)
    library.record_play(paths[2], when=now - 40 * 86400)
    smart = library.smart_playlist_tracks(
        {"artist": "Some Artist", "min_plays": 1}, now=now)
    check("smart playlist by artist + min plays",
          len(smart) == 2 and smart[0]["path"] == paths[1])
    stale = library.smart_playlist_tracks(
        {"not_played_days": 30}, now=now)
    check("smart playlist not played in 30 days",
          paths[1] not in [t["path"] for t in stale]
          and paths[2] in [t["path"] for t in stale])
    pid, count = library.create_smart_playlist(
        "ذكية تجريبية", {"genre": "Pop", "limit": 10})
    check("smart playlist created with rules saved",
          count == 2 and len(library.playlist_paths(pid)) == 2
          and library.refresh_smart_playlist(pid) == 2)

    # مكرر: نسخة من نفس الأغنية في فولدر تاني
    library.set_favorite(paths[1], True)  # الأصل يفضل، النسخة زيادة
    dup_dir = os.path.join(root, "dupmusic")
    os.makedirs(dup_dir, exist_ok=True)
    dup_path = os.path.join(dup_dir, "english-copy.wav")
    shutil.copyfile(paths[1], dup_path)
    library.scan_folders([dup_dir])
    groups = library.find_duplicates()
    check("duplicates detected by title/artist/duration",
          len(groups) == 1 and len(groups[0]["extras"]) == 1)
    dest = os.path.join(root, "SonaDuplicates")
    moved = library.move_duplicates(groups[0]["extras"], dest)
    check("duplicate extras moved to folder, not deleted",
          len(moved) == 1 and os.path.isfile(moved[0][1])
          and not os.path.isfile(moved[0][0])
          and library.find_duplicates() == [])

    stats = library.listening_stats(now=now)
    check("listening stats top artist/track/plays",
          stats["top_artist"] == "Some Artist"
          and stats["total_plays"] == 3
          and stats["estimated_seconds"] > 0
          and len(stats["per_day"]) == 7
          and stats["per_day"][-1]["plays"] == 2)
    library.close()

    # --- اختصارات عامة بمحاكاة user32 ---
    class FakeUser32:
        def __init__(self):
            self.registered = []
        def RegisterHotKey(self, hwnd, hid, mods, vk):
            self.registered.append(hid)
            return 1
        def UnregisterHotKey(self, hwnd, hid):
            self.registered.remove(hid)
            return 1

    fake = FakeUser32()
    hk = hotkeys.GlobalHotkeys(123, user32=fake)
    check("global hotkeys register/unregister (mocked user32)",
          hk.register() == ["toggle", "next", "previous"]
          and hotkeys.action_for_hotkey_id(2) == "next")
    hk.unregister()
    check("global hotkeys unregistered cleanly", fake.registered == [])


def main():
    root = tempfile.mkdtemp(prefix="sona-test-")
    try:
        music, paths = test_library(root)
        test_downloader(root)
        test_ffmpeg_and_fallback(root)
        test_library_extras(root, music, paths)
        test_queue()
        test_updater()
        test_paths_and_themes(root)
        test_v120_features(root, music, paths)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("\n%d passed, %d failed" % (PASSED, len(FAILED)))
    if FAILED:
        print("FAILED:", FAILED)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
