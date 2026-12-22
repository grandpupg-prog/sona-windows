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

from sona import UPSTREAM_BASELINE, lyrics, m3u, updater  # noqa: E402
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

    with open(os.path.join(music, "broken.mp3"), "w") as f:
        f.write("ده مش ملف صوت أصلاً")

    with open(os.path.join(music, "english.lrc"), "w", encoding="utf-8") as f:
        f.write("[00:00.00]First line\n[00:01.50]Second line\n"
                "[00:01.50][00:05.00]Chorus\n")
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
    check("embedded lyrics read", "سطر أول" in arabic["lyrics"])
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


def test_lyrics(music, paths):
    lines, synced = lyrics.load_lyrics(paths[1], "")
    check("lrc sidecar synced", synced and len(lines) == 4)
    check("lrc timestamps", lines[0] == (0, "First line")
          and lines[1][0] == 1500)
    check("lrc repeated chorus stamps",
          [t for t, text in lines if text == "Chorus"] == [1500, 5000])
    check("current line index",
          lyrics.current_line_index(lines, 1600) == 2
          and lyrics.current_line_index(lines, 0) == 0)
    plain, synced2 = lyrics.load_lyrics(paths[0], "سطر أول\nسطر تاني")
    check("embedded plain lyrics", not synced2 and plain[0] == "سطر أول")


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


def main():
    root = tempfile.mkdtemp(prefix="sona-test-")
    try:
        music, paths = test_library(root)
        test_lyrics(music, paths)
        test_queue()
        test_updater()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("\n%d passed, %d failed" % (PASSED, len(FAILED)))
    if FAILED:
        print("FAILED:", FAILED)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
