"""فحص ذاتي شامل لـSona Windows: واجهة offscreen + مزيكا تجريبية +
جلب/تحميل حقيقي صغير من يوتيوب + ثيمات ومسارات.

التشغيل: QT_QPA_PLATFORM=offscreen python tools/qa_check.py
(على لينكس من غير libEGL ممكن يحتاج stub في LD_LIBRARY_PATH.)
"""
import io
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          (" | " + str(extra) if extra else ""), flush=True)


def pump(app, seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


FAST = "--fast" in sys.argv


def main():
    from test_core import make_fixtures
    root = tempfile.mkdtemp(prefix="sona-qa-")
    music, paths, _wav = make_fixtures(root)
    from sona import backup as backup_mod, downloader, m3u
    from sona import paths as dlpaths, selfupdate, themes
    from sona.library import Library, read_tags
    from sona.ui import MainWindow

    # من غير نوافذ منبثقة تعلّق الفحص
    QMessageBox.warning = staticmethod(lambda *a, **k: None)
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    QMessageBox.question = staticmethod(
        lambda *a, **k: QMessageBox.No)
    app = QApplication(sys.argv)
    app.setLayoutDirection(Qt.RightToLeft)
    library = Library(data_dir=os.path.join(root, "data"))
    library.set_setting("auto_update_check", False)
    library.set_setting("channels_auto", False)
    dirs = dlpaths.dirs_under_root(
        os.path.join(root, "D-sim", "SonaDownloads"))
    library.set_setting("dl_video_dir", dirs["video_dir"])
    library.set_setting("dl_audio_dir", dirs["audio_dir"])
    library.set_setting("dl_ffmpeg_dir", dirs["ffmpeg_dir"])
    win = MainWindow(library)
    win.resize(1180, 760)
    win.show()
    pump(app, 0.5)
    check("window opens", win.isVisible())

    result = library.scan_folders([music])
    win.folders_list.addItem(music)
    win.show_tracks(library.all_tracks(), "كل الأغاني")
    pump(app)
    check("scan music folder", result["added"] >= 3, result)
    check("track table populated", win.track_table.rowCount() >= 3)

    pages_ok = True
    for i in range(win.pages.count()):
        win.pages.setCurrentIndex(i)
        pump(app, 0.12)
        pages_ok = pages_ok and win.pages.currentIndex() == i
    check("navigate all %d pages" % win.pages.count(), pages_ok)

    win.pages.setCurrentIndex(0)
    win.search.setText("English")
    pump(app)
    check("search filters", win.track_table.rowCount() == 1)
    win.search.setText("")
    win.sort_combo.setCurrentIndex(1)
    pump(app)
    check("sort works", win.track_table.rowCount() >= 3)
    check("artist groups",
          dict(library.groups("artist")).get("Some Artist") == 2)

    pid = library.create_playlist("قائمتي")
    library.add_to_playlist(pid, paths)
    library.set_favorite(paths[0], True)
    m3u_path = os.path.join(root, "export.m3u8")
    m3u.export_m3u(library.playlist_tracks(pid), m3u_path)
    check("playlist+favorites+M3U roundtrip",
          library.playlist_paths(pid) == paths
          and m3u.import_m3u(m3u_path) == paths)

    win._load_track(paths[1], autoplay=False)
    pump(app, 0.5)
    check("now page loads track (no lyrics UI)",
          win.now_title.text() != ""
          and not hasattr(win, "lyrics_list"))

    library.update_track_tags(paths[1], {"title": "English Song II"})
    check("tag edit written",
          read_tags(paths[1])["title"] == "English Song II")
    library.update_track_tags(paths[1], {"title": "English Song"})

    backup_path = os.path.join(root, "backup.zip")
    backup_mod.export_backup(library, backup_path)
    library.delete_playlist(pid)
    backup_mod.import_backup(library, backup_path)
    check("backup export/import",
          any(p["name"] == "قائمتي" for p in library.playlists()))

    win.pages.setCurrentIndex(3)
    win._refresh_dl_path_label()
    pump(app)
    check("download target path visible",
          dirs["video_dir"] in win.dl_path_label.text(),
          win.dl_path_label.text().replace("\n", " | "))

    if not FAST:
        # صيغ فيديو حديث حقيقي
        info = downloader.fetch_info("https://youtu.be/dQw4w9WgXcQ")
        opts = downloader.format_options(info, have_ffmpeg=True)
        kinds = [(o["kind"], o["height"]) for o in opts]
        check("real YouTube fetch_info", bool(info["title"]), info["title"])
        check("formats: 360 + merge qualities + audio",
              any(k == "video" and h == 360 for k, h in kinds)
              and any(k == "video_merge" and h >= 720 for k, h in kinds)
              and any(k == "audio" for k, h in kinds), kinds)
        win._download_info_ready(info, b"")
        pump(app)
        check("format combo populated", win.dl_format.count() == len(opts))

        # تحميل فعلي صغير (فيديو 19 ثانية) دمج + صوت
        zoo = downloader.fetch_info("https://youtu.be/jNQXAC9IVRw")
        zoo_opts = downloader.format_options(zoo, have_ffmpeg=True)
        choice = next(o for o in zoo_opts if o["kind"] == "video_merge")
        settings = win._download_settings()
        downloaded = downloader.download(zoo["webpage_url"], choice, settings)
        check("real merge download in chosen folder",
              os.path.getsize(downloaded) > 50000
              and os.path.dirname(downloaded) == dirs["video_dir"],
              downloaded)
        win._pending_download = (zoo["webpage_url"], choice, zoo)
        win._download_done(downloaded)
        pump(app)
        check("done status shows full path",
              downloaded in win.dl_status.text())
        check("history shows path",
              library.downloads()[0]["path"] == downloaded)
        audio_choice = next(o for o in zoo_opts if o["kind"] == "audio")
        audio_path = downloader.download(
            zoo["webpage_url"], audio_choice, settings)
        check("real audio download in audio folder",
              os.path.dirname(audio_path) == dirs["audio_dir"], audio_path)

    # ثيمات وسكرين شوتس
    win.dynamic_accent.setChecked(False)
    for key, _label in themes.theme_choices():
        win.theme_combo.setCurrentIndex(win.theme_combo.findData(key))
        pump(app, 0.12)
        assert themes.normalize_theme(library.get_setting(
            "theme", themes.DEFAULT_THEME)) == key
    check("all 6 themes apply + persist", True)
    win.pages.setCurrentIndex(0)
    win.show_tracks(library.all_tracks(), "كل الأغاني")
    for key, fname in [("purple", "preview-theme-purple.png"),
                       ("sunset", "preview-theme-sunset.png")]:
        win.theme_combo.setCurrentIndex(win.theme_combo.findData(key))
        pump(app, 0.35)
        out = os.path.join(ROOT, fname)
        win.grab().save(out)
        check("screenshot " + fname, os.path.getsize(out) > 10000)
    win.theme_combo.setCurrentIndex(win.theme_combo.findData("purple"))
    win.pages.setCurrentIndex(3)
    win._refresh_dl_path_label()
    pump(app, 0.35)
    out = os.path.join(ROOT, "preview-downloads.png")
    win.grab().save(out)
    check("screenshot downloads with visible path",
          os.path.getsize(out) > 10000)

    # مصغر/تراي/إحصائيات/ذكية/مكررات
    win.toggle_mini_player()
    pump(app, 0.25)
    check("mini player opens", win._mini.isVisible())
    win.toggle_mini_player()
    check("tray created or honestly unavailable",
          win._tray is None or win._tray.isVisible(),
          "tray=" + str(win._tray is not None))
    library.record_play(paths[1])
    win.refresh_stats()
    check("stats render", "مرات التشغيل" in win.stats_label.text())
    _pid, count = library.create_smart_playlist(
        "ذكية QA", {"artist": "Some Artist", "limit": 10})
    check("smart playlist", count >= 1, count)
    check("duplicates scan runs",
          isinstance(library.find_duplicates(), list))

    if not FAST:
        # قائمة انتظار حقيقية لينكين صوت
        win.dl_format.clear()
        win.dl_format.addItem("🎵 صوت", {"kind": "audio", "id": "bestaudio",
                                         "label": "صوت", "ext": "m4a"})
        win.dl_url.setText(
            "https://youtu.be/jNQXAC9IVRw https://youtu.be/jNQXAC9IVRw?t=5")
        win._add_links_to_queue()
        deadline = time.time() + 180
        while time.time() < deadline:
            pump(app, 0.5)
            counts = win.download_queue.counts()
            if counts["waiting"] == 0 and counts["downloading"] == 0:
                break
        counts = win.download_queue.counts()
        check("download queue processed 2 links", counts["done"] == 2,
              counts)

        try:
            items = downloader.fetch_playlist(
                "https://www.youtube.com/playlist?"
                "list=PLMC9KNkIncKtPzgY-5rmhvj7fax8fdxoj")
            check("real youtube playlist fetch", len(items) > 0, len(items))
        except Exception as exc:
            check("real youtube playlist fetch", False, str(exc)[:160])

    upd = None if FAST else selfupdate.check_for_update()
    check("self-update check silent/sane",
          upd is None or upd["version"] > "1.2.0", upd)
    check("global hotkeys inactive off-Windows", win._hotkeys is None)
    only_c = dlpaths.resolve_download_dirs(
        drives=[{"root": "C:\\", "free": 10**11, "writable": True}],
        system="win32")
    check("only-C blocks silent download", only_c["needs_choice"])

    win.close()
    library.close()
    passed = sum(1 for _n, ok in RESULTS if ok)
    print("\nQA: %d/%d passed" % (passed, len(RESULTS)), flush=True)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
