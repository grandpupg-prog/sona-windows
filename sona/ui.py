"""واجهة Sona Windows: عربي RTL، غامقة، ألوانها من صورة الألبوم."""
import datetime
import os
import urllib.request
import webbrowser

from PySide6.QtCore import (QFileSystemWatcher, QObject, Qt, QThread,
                            QTimer, QUrl, Signal)
from PySide6.QtGui import (QAction, QColor, QIcon, QKeySequence,
                           QPainter, QPixmap, QShortcut)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar,
    QPushButton, QScrollArea, QSlider, QSplitter, QStackedWidget,
    QStyle, QSystemTrayIcon, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from . import APP_NAME, UPSTREAM_BASELINE, UPSTREAM_REPO, VERSION
from . import applog
from . import backup as backup_mod
from . import downloader
from . import library as lib
from . import (hotkeys, m3u, paths, selfupdate,
               themes, updater)
from .queue import REPEAT_LABELS, PlayQueue

SORT_OPTIONS = [
    ("title", "العنوان"), ("artist", "الفنان"), ("album", "الألبوم"),
    ("duration", "المدة"), ("added_at", "الأحدث"),
]


def fmt_duration(seconds):
    seconds = int(seconds or 0)
    return "%d:%02d" % (seconds // 60, seconds % 60)


def sort_tracks(tracks, key):
    if key == "duration":
        return sorted(tracks, key=lambda t: t.get("duration") or 0)
    if key == "added_at":
        return sorted(tracks, key=lambda t: -(t.get("added_at") or 0))
    return sorted(tracks, key=lambda t: (
        (t.get(key) or "").lower(), t.get("album") or "",
        t.get("track_no") or 0, (t.get("title") or "").lower()))


class ScanWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(dict)

    def __init__(self, library, folders, excluded=None):
        super().__init__()
        self.library = library
        self.folders = folders
        self.excluded = excluded or []

    def run(self):
        result = self.library.scan_folders(
            self.folders, excluded=self.excluded,
            progress=lambda i, n, p: self.progress.emit(i, n, p))
        self.done.emit(result)


class UpdateWorker(QThread):
    notice = Signal(dict)
    finished_check = Signal(bool)  # هل لقينا حاجة؟

    def __init__(self, snoozed_upstream="", snoozed_windows=""):
        super().__init__()
        self.snoozed_upstream = snoozed_upstream
        self.snoozed_windows = snoozed_windows

    def run(self):
        found = False
        try:
            note = updater.check_upstream(
                snoozed_version=self.snoozed_upstream)
            if note:
                self.notice.emit(note)
                found = True
        except Exception:
            pass
        try:
            note = updater.check_windows_release(
                snoozed_version=self.snoozed_windows)
            if note:
                self.notice.emit(note)
                found = True
        except Exception:
            pass
        self.finished_check.emit(found)


class FetchInfoWorker(QThread):
    done = Signal(dict, bytes)
    failed = Signal(str)

    def __init__(self, url):
        super().__init__()
        self.url = url

    def run(self):
        try:
            info = downloader.fetch_info(self.url)
            thumb = b""
            if info.get("thumbnail"):
                try:
                    req = urllib.request.Request(
                        info["thumbnail"],
                        headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        thumb = resp.read()
                except Exception:
                    pass
            self.done.emit(info, thumb)
        except Exception as exc:
            self.failed.emit(str(exc))


class DownloadWorker(QThread):
    progress = Signal(int, str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, url, choice, settings):
        super().__init__()
        self.url = url
        self.choice = choice
        self.settings = settings

    def _hook(self, status):
        if status.get("status") == "downloading":
            total = status.get("total_bytes") or \
                status.get("total_bytes_estimate") or 0
            done = status.get("downloaded_bytes") or 0
            pct = int(done * 100 / total) if total else 0
            speed = status.get("speed") or 0
            text = "بيحمّل… %d%%" % pct
            if speed:
                text += " — %.1f م.ب/ث" % (speed / 1048576.0)
            self.progress.emit(pct, text)
        elif status.get("status") == "finished":
            self.progress.emit(100, "خلص التحميل، بيجهّز الملف…")

    def run(self):
        try:
            path = downloader.download(self.url, self.choice,
                                       self.settings,
                                       progress_hook=self._hook)
            self.done.emit(path)
        except Exception as exc:
            self.failed.emit(str(exc))


class FfmpegWorker(QThread):
    """تنزيل أداة الدمج ffmpeg مرة واحدة في الخلفية."""
    progress = Signal(int, str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, data_dir, ffmpeg_dir=""):
        super().__init__()
        self.data_dir = data_dir
        self.ffmpeg_dir = ffmpeg_dir

    def run(self):
        try:
            path = downloader.download_ffmpeg(
                progress_hook=lambda pct, text: self.progress.emit(pct, text),
                data_dir=self.data_dir,
                ffmpeg_dir=self.ffmpeg_dir or None)
            self.done.emit(path)
        except Exception as exc:
            self.failed.emit(str(exc))


class ErrorBridge(QObject):
    """جسر آمن بين معالج الأخطاء العام والواجهة (ممكن يتنادى من
    أي thread، والإشارة بتوصل لthread الواجهة)."""
    error = Signal(str, str)  # message, log_path


class ChannelCheckWorker(QThread):
    found = Signal(dict, dict)   # channel, video
    finished_all = Signal(int)

    def __init__(self, channels):
        super().__init__()
        self.channels = channels

    def run(self):
        count = 0
        for channel in self.channels:
            try:
                videos = downloader.channel_latest(channel["url"], limit=3)
            except Exception:
                continue
            if not videos:
                continue
            latest = videos[0]
            if channel.get("last_video_id") and \
                    latest["id"] != channel["last_video_id"]:
                self.found.emit(channel, latest)
                count += 1
            # أول مرة بنسجل الحالي بس من غير تنزيل القديم
            channel["_seen_id"] = latest["id"]
        self.finished_all.emit(count)


class QueueDownloadWorker(QThread):
    """شغلانة واحدة من قائمة انتظار التحميل: معلومات -> اختيار صيغة
    حسب التفضيل -> تحميل."""
    progress = Signal(int, str)
    done = Signal(object, str, dict)   # job, path, info
    failed = Signal(object, str)

    def __init__(self, job, settings, have_ffmpeg):
        super().__init__()
        self.job = job
        self.settings = settings
        self.have_ffmpeg = have_ffmpeg

    def _hook(self, status):
        if status.get("status") == "downloading":
            total = status.get("total_bytes") or \
                status.get("total_bytes_estimate") or 0
            done = status.get("downloaded_bytes") or 0
            pct = int(done * 100 / total) if total else 0
            self.progress.emit(pct, "بيحمّل من قائمة الانتظار… %d%%" % pct)

    def run(self):
        try:
            info = downloader.fetch_info(self.job["url"])
            options = downloader.format_options(
                info, have_ffmpeg=self.have_ffmpeg)
            choice = downloader.choose_option(
                options, self.job.get("preference"))
            if not choice:
                raise ValueError("ملقيتش صيغة مناسبة في اللينك ده")
            if choice.get("needs_ffmpeg") and not self.have_ffmpeg:
                # من غير أداة الدمج ننزل لأحسن حاجة جاهزة (360/صوت)
                ready = [o for o in options if not o.get("needs_ffmpeg")]
                choice = downloader.choose_option(
                    ready, self.job.get("preference")) or choice
            self.job["choice"] = choice
            path = downloader.download(
                info.get("webpage_url") or self.job["url"], choice,
                self.settings, progress_hook=self._hook)
            self.done.emit(self.job, path, info)
        except Exception as exc:
            self.failed.emit(self.job, str(exc))


class PlaylistFetchWorker(QThread):
    done = Signal(list)
    failed = Signal(str)

    def __init__(self, url):
        super().__init__()
        self.url = url

    def run(self):
        try:
            self.done.emit(downloader.fetch_playlist(self.url))
        except Exception as exc:
            self.failed.emit(str(exc))


class SelfUpdateWorker(QThread):
    """فحص/تنزيل تحديث صغير (كود بس) في الخلفية."""
    checked = Signal(object)       # update dict أو None
    staged = Signal(str)           # version
    failed = Signal(str)

    def __init__(self, mode, update=None, download_root=""):
        super().__init__()
        self.mode = mode
        self.update = update
        self.download_root = download_root

    def run(self):
        try:
            if self.mode == "check":
                self.checked.emit(selfupdate.check_for_update())
            else:
                selfupdate.download_and_stage(
                    self.update, download_root=self.download_root)
                self.staged.emit(self.update["version"])
        except Exception as exc:
            self.failed.emit(str(exc))


class StatsChart(QWidget):
    """رسم أعمدة بسيط لتشغيلات آخر 7 أيام."""
    def __init__(self):
        super().__init__()
        self.per_day = []
        self.setMinimumHeight(150)

    def set_data(self, per_day):
        self.per_day = per_day or []
        self.update()

    def paintEvent(self, _event):
        if not self.per_day:
            return
        painter = QPainter(self)
        width, height = self.width(), self.height()
        max_plays = max([d["plays"] for d in self.per_day] + [1])
        slot = width / max(len(self.per_day), 1)
        bar_w = min(48, slot * 0.55)
        accent = self.palette().highlight().color()
        painter.setPen(self.palette().text().color())
        for i, day in enumerate(self.per_day):
            bar_h = (height - 42) * day["plays"] / max_plays
            x = i * slot + (slot - bar_w) / 2
            y = height - 24 - bar_h
            painter.fillRect(int(x), int(y), int(bar_w), int(bar_h), accent)
            painter.drawText(int(i * slot), height - 6, int(slot), 16,
                             Qt.AlignCenter, day["day"][5:])
            painter.drawText(int(i * slot), int(y) - 18, int(slot), 16,
                             Qt.AlignCenter, str(day["plays"]))
        painter.end()


class MiniPlayer(QWidget):
    """مشغل مصغر دايماً فوق باقي البرامج."""
    def __init__(self, window):
        super().__init__(None, Qt.WindowStaysOnTopHint | Qt.Tool)
        self.window = window
        self.setWindowTitle("Sona — مصغر")
        self.resize(340, 92)
        layout = QHBoxLayout(self)
        self.cover = QLabel("🎵")
        self.cover.setFixedSize(56, 56)
        self.cover.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.cover)
        col = QVBoxLayout()
        self.title = QLabel("مفيش حاجة شغالة")
        self.title.setWordWrap(True)
        self.artist = QLabel("")
        col.addWidget(self.title)
        col.addWidget(self.artist)
        layout.addLayout(col, 1)
        for label, slot in [("⏮", window.play_previous),
                            ("▶", window.toggle_play),
                            ("⏭", lambda: window.play_next(auto=False))]:
            btn = QPushButton(label)
            btn.clicked.connect(slot)
            layout.addWidget(btn)
            if label == "▶":
                self.play_btn = btn

    def refresh(self, title, artist, playing):
        self.title.setText(title or "مفيش حاجة شغالة")
        self.artist.setText(artist or "")
        self.play_btn.setText("⏸" if playing else "▶")


class MainWindow(QMainWindow):
    def __init__(self, library):
        super().__init__()
        self.library = library
        self.setWindowTitle(APP_NAME)
        self.resize(1180, 760)
        self.accent = (24, 119, 242)
        self.queue = PlayQueue()
        self.current_tracks = []       # المعروضة حالياً بعد البحث
        self.source_tracks = []        # قبل البحث
        self.current_view = ("tracks", None)
        self.current_playlist_id = None
        self._pending_seek = None
        self._sleep_timer = QTimer(self)
        self._sleep_timer.setSingleShot(True)
        self._sleep_timer.timeout.connect(self._sleep_stop)
        self._scan_worker = None
        self._update_worker = None
        self._notice = None
        self._fetch_worker = None
        self._download_worker = None
        self._ffmpeg_worker = None
        self._pending_after_ffmpeg = None
        self._channel_worker = None
        self._dl_info = None
        self._dl_options = []
        self._watcher = QFileSystemWatcher(self)
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.timeout.connect(self.rescan)
        self._watcher.directoryChanged.connect(
            lambda _p: self._watch_timer.start(2500))

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.mediaStatusChanged.connect(self._on_media_status)
        self.player.playbackStateChanged.connect(self._on_state)

        # سجل أخطاء: أي استثناء غير متوقع يتكتب في ملف log وتظهر
        # رسالة عربي بدل ما البرنامج يقفل في صمت
        self._error_bridge = ErrorBridge(self)
        self._error_bridge.error.connect(self._show_unexpected_error)
        applog.install_excepthook(
            data_dir=self.library.data_dir,
            on_error=lambda msg, path: self._error_bridge.error.emit(
                msg, path or ""))
        self.download_queue = downloader.DownloadQueue()
        self._queue_worker = None
        self._playlist_worker = None
        self._selfupdate_worker = None
        self._pending_selfupdate = None
        self._tray = None
        self._mini = None
        self._hotkeys = None
        self._build_ui()
        self._apply_style()
        self._setup_tray()
        self._setup_hotkeys()
        self._restore_settings()
        self.refresh_sidebar()
        self.show_tracks(self.library.all_tracks(), "كل الأغاني")
        self._restore_session()
        if self.library.get_setting("auto_update_check", True):
            QTimer.singleShot(1200, lambda: self.check_updates(manual=False))
        QTimer.singleShot(2000, self._startup_tasks)

    # ================= بناء الواجهة =================
    def _build_ui(self):
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # بانر تحديث المطور
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        bl = QHBoxLayout(self.banner)
        self.banner_label = QLabel("")
        self.banner_label.setWordWrap(True)
        bl.addWidget(self.banner_label, 1)
        open_btn = QPushButton("افتح صفحة الإصدار")
        open_btn.clicked.connect(self._open_notice)
        bl.addWidget(open_btn)
        snooze_btn = QPushButton("فكّرني بعدين")
        snooze_btn.clicked.connect(self._snooze_notice)
        bl.addWidget(snooze_btn)
        self.banner.hide()
        root.addWidget(self.banner)

        splitter = QSplitter(Qt.Horizontal)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(230)
        self.sidebar.currentItemChanged.connect(self._sidebar_changed)
        splitter.addWidget(self.sidebar)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(10, 10, 10, 10)
        top = QHBoxLayout()
        self.view_title = QLabel("كل الأغاني")
        self.view_title.setObjectName("viewTitle")
        top.addWidget(self.view_title, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("ابحث في الأغاني والفنانين والألبومات…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_search)
        top.addWidget(self.search, 1)
        self.sort_combo = QComboBox()
        for key, label in SORT_OPTIONS:
            self.sort_combo.addItem("ترتيب: " + label, key)
        self.sort_combo.currentIndexChanged.connect(self._sort_changed)
        top.addWidget(self.sort_combo)
        rl.addLayout(top)

        self.pages = QStackedWidget()
        self.track_table = self._make_track_table()
        self.pages.addWidget(self.track_table)

        self.group_list = QListWidget()
        self.group_list.itemDoubleClicked.connect(self._group_opened)
        self.group_list.itemClicked.connect(self._group_opened)
        self.group_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.group_list.customContextMenuRequested.connect(self._group_menu)
        self.pages.addWidget(self.group_list)

        playlist_page = QWidget()
        pl = QVBoxLayout(playlist_page)
        pl.setContentsMargins(0, 0, 0, 0)
        btns = QHBoxLayout()
        for label, slot in [
                ("بلاي ليست جديدة", self._new_playlist),
                ("إعادة تسمية", self._rename_playlist),
                ("حذف", self._delete_playlist),
                ("استيراد M3U", self._import_m3u),
                ("تصدير M3U", self._export_m3u),
                ("⬆ فوق", lambda: self._move_playlist_item(-1)),
                ("⬇ تحت", lambda: self._move_playlist_item(1)),
                ("شيل من البلاي ليست", self._remove_playlist_item),
                ("⚡ بلاي ليست ذكية", self._new_smart_playlist),
                ("🔄 حدّث الذكية", self._refresh_smart_playlist)]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch(1)
        pl.addLayout(btns)
        self.playlist_table = self._make_track_table()
        pl.addWidget(self.playlist_table)
        self.pages.addWidget(playlist_page)

        self.pages.addWidget(self._make_downloads_page())
        self.pages.addWidget(self._make_settings_page())
        self.pages.addWidget(self._make_now_page())
        self.pages.addWidget(self._make_stats_page())
        rl.addWidget(self.pages, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)
        root.addWidget(self._make_player_bar())
        self.setCentralWidget(central)
        self.statusBar().showMessage("جاهز")
        self._shortcuts()

    def _make_track_table(self):
        table = QTableWidget(0, 5)
        table.setHorizontalHeaderLabels(
            ["العنوان", "الفنان", "الألبوم", "المدة", "♥"])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeToContents)
        table.setContextMenuPolicy(Qt.CustomContextMenu)
        table.customContextMenuRequested.connect(
            lambda pos, t=table: self._track_menu(t, pos))
        table.cellDoubleClicked.connect(
            lambda row, _c, t=table: self._play_from_table(t, row))
        return table

    def _make_settings_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        form = QVBoxLayout(inner)

        form.addWidget(QLabel("<b>فولدرات المزيكا</b>"))
        self.folders_list = QListWidget()
        self.folders_list.setMaximumHeight(110)
        form.addWidget(self.folders_list)
        row = QHBoxLayout()
        for label, slot in [("ضيف فولدر", self._add_folder),
                            ("شيل الفولدر المحدد", self._remove_folder),
                            ("افحص من جديد", self.rescan)]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        form.addLayout(row)
        self.auto_watch = QCheckBox(
            "حدّث المكتبة لوحدها لما ملفات تتضاف أو تتمسح")
        self.auto_watch.toggled.connect(self._auto_watch_toggled)
        form.addWidget(self.auto_watch)

        form.addWidget(QLabel("<b>فولدرات مستبعدة من المكتبة</b>"))
        self.excluded_list = QListWidget()
        self.excluded_list.setMaximumHeight(80)
        form.addWidget(self.excluded_list)
        row = QHBoxLayout()
        for label, slot in [("استبعد فولدر", self._add_excluded),
                            ("شيل الاستبعاد المحدد", self._remove_excluded)]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        form.addLayout(row)

        form.addWidget(QLabel("<b>إعدادات التنزيل</b>"))
        dl_form = QFormLayout()
        self.dl_video_dir = QLineEdit()
        self.dl_audio_dir = QLineEdit()
        for label, edit, key in [
                ("فولدر الفيديوهات", self.dl_video_dir, "dl_video_dir"),
                ("فولدر الأغاني", self.dl_audio_dir, "dl_audio_dir")]:
            r = QHBoxLayout()
            r.addWidget(edit, 1)
            pick = QPushButton("اختار…")
            pick.clicked.connect(
                lambda _=False, e=edit, k=key: self._pick_dir(e, k))
            r.addWidget(pick)
            dl_form.addRow(label, r)
            edit.editingFinished.connect(
                lambda e=edit, k=key: self._dl_dir_edited(e, k))
        self.dl_rate = QLineEdit()
        self.dl_rate.setPlaceholderText("فاضي = من غير حد")
        dl_form.addRow("حد السرعة (كيلوبايت/ث)", self.dl_rate)
        self.dl_rate.editingFinished.connect(self._dl_rate_changed)
        self.dl_proxy = QLineEdit()
        self.dl_proxy.setPlaceholderText("مثال: socks5://127.0.0.1:1080")
        dl_form.addRow("وكيل (Proxy)", self.dl_proxy)
        self.dl_proxy.editingFinished.connect(
            lambda: self.library.set_setting("dl_proxy",
                                             self.dl_proxy.text().strip()))
        self.dl_subs = QCheckBox("حمّل ترجمة/كابشن لو متاحة")
        self.dl_subs.toggled.connect(
            lambda on: self.library.set_setting("dl_subtitles", on))
        dl_form.addRow("", self.dl_subs)
        self.dl_sub_langs = QLineEdit()
        dl_form.addRow("لغات الترجمة", self.dl_sub_langs)
        self.dl_sub_langs.editingFinished.connect(
            lambda: self.library.set_setting(
                "dl_subtitle_langs", self.dl_sub_langs.text().strip()))
        self.dl_extra = QLineEdit()
        self.dl_extra.setPlaceholderText("مثال: --limit-rate 500K")
        dl_form.addRow("أمر yt-dlp مخصص", self.dl_extra)
        self.dl_extra.editingFinished.connect(
            lambda: self.library.set_setting("dl_extra_args",
                                             self.dl_extra.text().strip()))
        form.addLayout(dl_form)
        self.ffmpeg_label = QLabel("")
        self.ffmpeg_label.setWordWrap(True)
        form.addWidget(self.ffmpeg_label)

        form.addWidget(QLabel("<b>القنوات المتابَعة</b> "
                              "(فيديوهاتها الجديدة تتنزّل صوت عند الفتح)"))
        self.channels_list = QListWidget()
        self.channels_list.setMaximumHeight(90)
        form.addWidget(self.channels_list)
        row = QHBoxLayout()
        for label, slot in [("تابع قناة بلينك", self._add_channel),
                            ("شيل القناة المحددة", self._remove_channel),
                            ("افحص القنوات دلوقتي", self.check_channels)]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        form.addLayout(row)
        self.channels_auto = QCheckBox("افحص القنوات المتابَعة عند الفتح")
        self.channels_auto.toggled.connect(
            lambda on: self.library.set_setting("channels_auto", on))
        form.addWidget(self.channels_auto)

        form.addWidget(QLabel("<b>النسخ الاحتياطي</b>"))
        row = QHBoxLayout()
        for label, slot in [("اعمل نسخة احتياطية…", self._export_backup),
                            ("استعيد نسخة…", self._import_backup)]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            row.addWidget(b)
        self.backup_schedule = QComboBox()
        for value, label in [("off", "من غير جدولة"),
                             ("daily", "يومياً عند الفتح"),
                             ("weekly", "أسبوعياً عند الفتح")]:
            self.backup_schedule.addItem(label, value)
        self.backup_schedule.currentIndexChanged.connect(
            lambda: self.library.set_setting(
                "backup_schedule", self.backup_schedule.currentData()))
        row.addWidget(self.backup_schedule)
        row.addStretch(1)
        form.addLayout(row)
        form.addWidget(QLabel(
            "النسخة فيها البلاي ليست والمفضلة والسجل والإعدادات وسجل "
            "التنزيلات والقنوات. النسخة مش مشفرة بكلمة سر."))

        form.addWidget(QLabel("<b>المظهر والتبويبات</b>"))
        row = QHBoxLayout()
        row.addWidget(QLabel("الثيم"))
        self.theme_combo = QComboBox()
        for key, label in themes.theme_choices():
            self.theme_combo.addItem(label, key)
        self.theme_combo.currentIndexChanged.connect(self._theme_changed)
        row.addWidget(self.theme_combo)
        self.dynamic_accent = QCheckBox("لون مميز من صورة الألبوم")
        self.dynamic_accent.setChecked(True)
        self.dynamic_accent.toggled.connect(self._dynamic_accent_toggled)
        row.addWidget(self.dynamic_accent)
        row.addStretch(1)
        form.addLayout(row)
        self.tab_checks = {}
        tabs_row = QHBoxLayout()
        for key, label in [("artist", "الفنانين"), ("album", "الألبومات"),
                           ("genre", "الأنواع"), ("folder", "الفولدرات"),
                           ("recent", "الأخيرة"), ("top", "الأكثر تشغيلاً"),
                           ("downloads", "التنزيلات")]:
            check = QCheckBox(label)
            check.setChecked(True)
            check.toggled.connect(
                lambda on, k=key: self._tab_visibility(k, on))
            self.tab_checks[key] = check
            tabs_row.addWidget(check)
        form.addLayout(tabs_row)

        form.addWidget(QLabel("<b>المشغل المصغر والتراي والاختصارات</b>"))
        row = QHBoxLayout()
        mini_btn = QPushButton("🗔 افتح المشغل المصغر (دايماً فوق)")
        mini_btn.clicked.connect(self.toggle_mini_player)
        row.addWidget(mini_btn)
        row.addStretch(1)
        form.addLayout(row)
        self.minimize_tray = QCheckBox(
            "التصغير يروح لشريط المهام جنب الساعة (التراي)")
        self.minimize_tray.toggled.connect(
            lambda on: self.library.set_setting("minimize_to_tray", on))
        form.addWidget(self.minimize_tray)
        self.close_tray = QCheckBox(
            "القفل يخفي البرنامج في التراي بدل ما يقفل خالص")
        self.close_tray.toggled.connect(
            lambda on: self.library.set_setting("close_to_tray", on))
        form.addWidget(self.close_tray)
        self.global_hotkeys = QCheckBox(
            "اختصارات كيبورد عامة على ويندوز: Ctrl+Alt+Space "
            "تشغيل/إيقاف، Ctrl+Alt+الأسهم للتالي/السابق")
        self.global_hotkeys.toggled.connect(self._hotkeys_toggled)
        form.addWidget(self.global_hotkeys)

        form.addWidget(QLabel("<b>أغاني مكررة</b>"))
        row = QHBoxLayout()
        dup_btn = QPushButton("🔍 اكشف الأغاني المكررة")
        dup_btn.clicked.connect(self._show_duplicates)
        row.addWidget(dup_btn)
        row.addStretch(1)
        form.addLayout(row)

        form.addWidget(QLabel("<b>تحديث نسخة الويندوز (تحديث صغير)</b>"))
        self.selfupdate_label = QLabel(
            "التحديثات الجاية بتنزل كود بس (عشرات الكيلوبايت) من "
            "الريبو بدل EXE كامل، وتتفعّل بعد إعادة التشغيل، ولو "
            "باظت البرنامج بيرجع للنسخة اللي قبلها لوحده.")
        self.selfupdate_label.setWordWrap(True)
        form.addWidget(self.selfupdate_label)
        row = QHBoxLayout()
        check_upd = QPushButton("افحص تحديث صغير دلوقتي")
        check_upd.clicked.connect(self._check_selfupdate)
        row.addWidget(check_upd)
        row.addStretch(1)
        form.addLayout(row)

        form.addWidget(QLabel("<b>التحديثات</b>"))
        self.auto_check = QCheckBox(
            "افحص تحديثات مطور Sona الأصلي تلقائياً عند الفتح")
        self.auto_check.toggled.connect(
            lambda on: self.library.set_setting("auto_update_check", on))
        form.addWidget(self.auto_check)
        manual = QPushButton("افحص التحديثات دلوقتي")
        manual.clicked.connect(lambda: self.check_updates(manual=True))
        form.addWidget(manual)
        about = QLabel(
            "<b>%s</b> إصدار %s<br><br>"
            "نسخة ويندوز <b>غير رسمية</b> مستوحاة من مشروع Sona للأندرويد، "
            "مكتوبة من الصفر للويندوز.<br>"
            "المشروع الأصلي: <a href='https://github.com/%s'>github.com/%s</a><br>"
            "إصدار Sona الأصلي اللي النسخة دي مواكباه: %s<br>"
            "الرخصة: GPL-3.0 — المصدر متاح بنفس الرخصة.<br>"
            "مزيكتك وبياناتك على جهازك في %%APPDATA%%\\SonaWindows، "
            "والنت بيستخدم لفحص التحديثات والتنزيل "
            "لما تطلبها بس."
            % (APP_NAME, VERSION, UPSTREAM_REPO, UPSTREAM_REPO,
               UPSTREAM_BASELINE))
        about.setWordWrap(True)
        about.setOpenExternalLinks(True)
        form.addWidget(about)
        form.addStretch(1)
        scroll.setWidget(inner)
        layout.addWidget(scroll)
        return page

    def _make_now_page(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        left = QVBoxLayout()
        self.big_cover = QLabel("🎵")
        self.big_cover.setAlignment(Qt.AlignCenter)
        self.big_cover.setMinimumSize(320, 320)
        self.big_cover.setObjectName("bigCover")
        left.addWidget(self.big_cover)
        self.video_widget = QVideoWidget()
        self.video_widget.setMinimumSize(320, 200)
        self.video_widget.hide()
        left.addWidget(self.video_widget)
        self.player.setVideoOutput(self.video_widget)
        self.now_title = QLabel("")
        self.now_title.setObjectName("viewTitle")
        self.now_title.setWordWrap(True)
        left.addWidget(self.now_title)
        self.now_artist = QLabel("")
        left.addWidget(self.now_artist)
        left.addStretch(1)
        layout.addLayout(left, 1)
        right = QVBoxLayout()
        right.addWidget(QLabel("قائمة التشغيل"))
        self.queue_list = QListWidget()
        self.queue_list.itemDoubleClicked.connect(self._queue_jump)
        self.queue_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.queue_list.customContextMenuRequested.connect(self._queue_menu)
        right.addWidget(self.queue_list)
        layout.addLayout(right, 1)
        return page

    def _make_player_bar(self):
        bar = QFrame()
        bar.setObjectName("playerBar")
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(12, 6, 12, 8)
        seek_row = QHBoxLayout()
        self.time_label = QLabel("0:00")
        seek_row.addWidget(self.time_label)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.sliderMoved.connect(self.player.setPosition)
        seek_row.addWidget(self.seek, 1)
        self.duration_label = QLabel("0:00")
        seek_row.addWidget(self.duration_label)
        layout.addLayout(seek_row)

        row = QHBoxLayout()
        self.mini_cover = QLabel("🎵")
        self.mini_cover.setFixedSize(52, 52)
        self.mini_cover.setAlignment(Qt.AlignCenter)
        row.addWidget(self.mini_cover)
        info = QVBoxLayout()
        self.mini_title = QLabel("مفيش حاجة شغالة")
        self.mini_title.setObjectName("miniTitle")
        self.mini_artist = QLabel("")
        info.addWidget(self.mini_title)
        info.addWidget(self.mini_artist)
        row.addLayout(info, 1)

        self.fav_btn = QPushButton("♡")
        self.fav_btn.clicked.connect(self._toggle_current_favorite)
        row.addWidget(self.fav_btn)
        self.shuffle_btn = QPushButton("🔀")
        self.shuffle_btn.setCheckable(True)
        self.shuffle_btn.setToolTip("خلط")
        self.shuffle_btn.toggled.connect(self._shuffle_toggled)
        row.addWidget(self.shuffle_btn)
        prev_btn = QPushButton("⏮")
        prev_btn.clicked.connect(self.play_previous)
        row.addWidget(prev_btn)
        self.play_btn = QPushButton("▶")
        self.play_btn.setObjectName("playBtn")
        self.play_btn.clicked.connect(self.toggle_play)
        row.addWidget(self.play_btn)
        next_btn = QPushButton("⏭")
        next_btn.clicked.connect(lambda: self.play_next(auto=False))
        row.addWidget(next_btn)
        self.repeat_btn = QPushButton("🔁")
        self.repeat_btn.setToolTip(REPEAT_LABELS[self.queue.repeat])
        self._init_download_dirs()
        rate = self.library.get_setting("dl_rate_kbps", 0)
        self.dl_rate.setText(str(rate) if rate else "")
        self.dl_proxy.setText(self.library.get_setting("dl_proxy", ""))
        self.dl_subs.setChecked(
            bool(self.library.get_setting("dl_subtitles", False)))
        self.dl_sub_langs.setText(
            self.library.get_setting("dl_subtitle_langs", "ar,en"))
        self.dl_extra.setText(self.library.get_setting("dl_extra_args", ""))
        self._refresh_ffmpeg_ui()
        self.excluded_list.clear()
        for folder in self.library.get_setting("excluded_folders", []):
            self.excluded_list.addItem(folder)
        self.auto_watch.setChecked(
            bool(self.library.get_setting("auto_watch", True)))
        self._update_watcher()
        self.channels_auto.setChecked(
            bool(self.library.get_setting("channels_auto", True)))
        self.refresh_channels()
        schedule = self.library.get_setting("backup_schedule", "off")
        for i in range(self.backup_schedule.count()):
            if self.backup_schedule.itemData(i) == schedule:
                self.backup_schedule.setCurrentIndex(i)
        theme = themes.normalize_theme(
            self.library.get_setting("theme", themes.DEFAULT_THEME))
        for i in range(self.theme_combo.count()):
            if self.theme_combo.itemData(i) == theme:
                self.theme_combo.setCurrentIndex(i)
        if hasattr(self, "dynamic_accent"):
            self.dynamic_accent.blockSignals(True)
            self.dynamic_accent.setChecked(bool(
                self.library.get_setting("dynamic_accent", True)))
            self.dynamic_accent.blockSignals(False)
        for attr, key, default in [
                ("minimize_tray", "minimize_to_tray", True),
                ("close_tray", "close_to_tray", False),
                ("global_hotkeys", "global_hotkeys", True)]:
            if hasattr(self, attr):
                box = getattr(self, attr)
                box.blockSignals(True)
                box.setChecked(bool(self.library.get_setting(key, default)))
                box.blockSignals(False)
        hidden = set(self.library.get_setting("hidden_tabs", []))
        for key, check in self.tab_checks.items():
            check.blockSignals(True)
            check.setChecked(key not in hidden)
            check.blockSignals(False)
        self.repeat_btn.clicked.connect(self._cycle_repeat)
        row.addWidget(self.repeat_btn)
        sleep_btn = QPushButton("🌙")
        sleep_btn.setToolTip("مؤقت النوم")
        sleep_btn.clicked.connect(self._sleep_menu)
        row.addWidget(sleep_btn)
        row.addWidget(QLabel("🔊"))
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.setFixedWidth(110)
        self.volume.valueChanged.connect(self._volume_changed)
        row.addWidget(self.volume)
        speed_btn = QPushButton("⏩ السرعة")
        speed_btn.clicked.connect(self._speed_menu)
        row.addWidget(speed_btn)
        eq_btn = QPushButton("🎚")
        eq_btn.setToolTip("الإكولايزر")
        eq_btn.clicked.connect(self._equalizer_info)
        row.addWidget(eq_btn)
        mini = QPushButton("🗔 مصغر")
        mini.setToolTip("مشغل مصغر دايماً فوق")
        mini.clicked.connect(self.toggle_mini_player)
        row.addWidget(mini)
        expand = QPushButton("⤢ المشغل")
        expand.clicked.connect(lambda: self.pages.setCurrentIndex(5))
        row.addWidget(expand)
        layout.addLayout(row)
        return bar

    def _shortcuts(self):
        QShortcut(QKeySequence(Qt.Key_Space), self,
                  activated=self._space_pressed)
        QShortcut(QKeySequence("Ctrl+Right"), self,
                  activated=lambda: self.play_next(auto=False))
        QShortcut(QKeySequence("Ctrl+Left"), self,
                  activated=self.play_previous)
        for key in (Qt.Key_MediaPlay, Qt.Key_MediaPause,
                    Qt.Key_MediaTogglePlayPause):
            QShortcut(QKeySequence(key), self, activated=self.toggle_play)
        QShortcut(QKeySequence(Qt.Key_MediaNext), self,
                  activated=lambda: self.play_next(auto=False))
        QShortcut(QKeySequence(Qt.Key_MediaPrevious), self,
                  activated=self.play_previous)

    def _space_pressed(self):
        focus = self.focusWidget()
        if isinstance(focus, (QLineEdit, QComboBox)):
            return
        self.toggle_play()

    def _apply_style(self):
        theme_name = self.library.get_setting("theme", themes.DEFAULT_THEME) \
            if hasattr(self, "library") else themes.DEFAULT_THEME
        palette = themes.get_theme(theme_name)
        dynamic = True
        if hasattr(self, "library"):
            dynamic = bool(self.library.get_setting("dynamic_accent", True))
        r, g, b = self.accent if dynamic else palette["accent"]
        accent = "rgb(%d,%d,%d)" % (r, g, b)
        bg, panel, card, text, muted, line = (
            palette["bg"], palette["panel"], palette["card"],
            palette["text"], palette["muted"], palette["line"])
        self.setStyleSheet("""
        QMainWindow, QWidget { background:%(bg)s; color:%(text)s;
            font-size:14px; }
        #sidebar { background:%(panel)s; border:none; padding:8px; }
        #sidebar::item { padding:9px 10px; border-radius:8px; }
        #sidebar::item:selected { background:%(a)s; color:white; }
        #viewTitle { font-size:22px; font-weight:bold; }
        #miniTitle { font-size:15px; font-weight:bold; }
        #playerBar { background:%(panel)s; border-top:2px solid %(a)s; }
        #banner { background:%(a)s; }
        #banner QLabel { color:white; font-weight:bold; }
        #bigCover { background:%(panel)s; border-radius:16px; font-size:90px; }
        QTableWidget { background:%(card)s; gridline-color:%(line)s;
            border:none; }
        QTableWidget::item { padding:6px; }
        QTableWidget::item:selected { background:%(a)s; color:white; }
        QHeaderView::section { background:%(panel)s; color:%(muted)s;
            border:none; padding:7px; }
        QListWidget { background:%(card)s; border:none; }
        QListWidget::item { padding:7px; }
        QListWidget::item:selected { background:%(a)s; color:white; }
        QPushButton { background:%(line)s; border:none; border-radius:9px;
            padding:7px 13px; }
        QPushButton:hover { background:%(a)s; color:white; }
        QPushButton:checked { background:%(a)s; color:white; }
        #playBtn { background:%(a)s; color:white; font-size:20px;
            border-radius:22px; padding:8px 18px; }
        QLineEdit, QComboBox { background:%(panel)s; border:1px solid %(line)s;
            border-radius:9px; padding:7px 10px; }
        QSlider::groove:horizontal { height:5px; background:%(line)s;
            border-radius:2px; }
        QSlider::handle:horizontal { width:14px; margin:-5px 0;
            border-radius:7px; background:%(a)s; }
        QSlider::sub-page:horizontal { background:%(a)s; border-radius:2px; }
        QStatusBar { background:%(panel)s; color:%(muted)s; }
        """ % {"a": accent, "bg": bg, "panel": panel, "card": card,
               "text": text, "muted": muted, "line": line})

    # ================= الإعدادات والجلسة =================
    def _restore_settings(self):
        folders = self.library.get_setting("folders", [])
        self.folders_list.clear()
        for folder in folders:
            self.folders_list.addItem(folder)
        self.auto_check.setChecked(
            bool(self.library.get_setting("auto_update_check", True)))
        sort_key = self.library.get_setting("sort", "title")
        for i in range(self.sort_combo.count()):
            if self.sort_combo.itemData(i) == sort_key:
                self.sort_combo.setCurrentIndex(i)
        volume = self.library.get_setting("volume", 80)
        self.volume.setValue(int(volume))
        self.audio.setVolume(int(volume) / 100.0)
        self.queue.shuffle = bool(self.library.get_setting("shuffle", False))
        self.shuffle_btn.setChecked(self.queue.shuffle)
        self.queue.repeat = self.library.get_setting("repeat", "off")
        if self.queue.repeat not in REPEAT_LABELS:
            self.queue.repeat = "off"
        self.repeat_btn.setToolTip(REPEAT_LABELS[self.queue.repeat])
        self._init_download_dirs()
        rate = self.library.get_setting("dl_rate_kbps", 0)
        self.dl_rate.setText(str(rate) if rate else "")
        self.dl_proxy.setText(self.library.get_setting("dl_proxy", ""))
        self.dl_subs.setChecked(
            bool(self.library.get_setting("dl_subtitles", False)))
        self.dl_sub_langs.setText(
            self.library.get_setting("dl_subtitle_langs", "ar,en"))
        self.dl_extra.setText(self.library.get_setting("dl_extra_args", ""))
        self._refresh_ffmpeg_ui()
        self.excluded_list.clear()
        for folder in self.library.get_setting("excluded_folders", []):
            self.excluded_list.addItem(folder)
        self.auto_watch.setChecked(
            bool(self.library.get_setting("auto_watch", True)))
        self._update_watcher()
        self.channels_auto.setChecked(
            bool(self.library.get_setting("channels_auto", True)))
        self.refresh_channels()
        schedule = self.library.get_setting("backup_schedule", "off")
        for i in range(self.backup_schedule.count()):
            if self.backup_schedule.itemData(i) == schedule:
                self.backup_schedule.setCurrentIndex(i)
        theme = themes.normalize_theme(
            self.library.get_setting("theme", themes.DEFAULT_THEME))
        for i in range(self.theme_combo.count()):
            if self.theme_combo.itemData(i) == theme:
                self.theme_combo.setCurrentIndex(i)
        hidden = set(self.library.get_setting("hidden_tabs", []))
        for key, check in self.tab_checks.items():
            check.blockSignals(True)
            check.setChecked(key not in hidden)
            check.blockSignals(False)

    def folders(self):
        return [self.folders_list.item(i).text()
                for i in range(self.folders_list.count())]

    def _save_session(self):
        self.library.set_setting("last_queue", self.queue.ordered_paths())
        self.library.set_setting("last_index", self.queue.current_queue_pos())
        self.library.set_setting("last_position", self.player.position())

    def _restore_session(self):
        paths = [p for p in self.library.get_setting("last_queue", [])
                 if os.path.isfile(p)]
        if not paths:
            if not self.folders():
                self.statusBar().showMessage(
                    "ضيف فولدر مزيكا من الإعدادات عشان نبدأ 🎵")
            return
        index = self.library.get_setting("last_index", 0)
        self.queue.set_queue(paths, 0)
        # نرجع لنفس الموضع في ترتيب التشغيل المحفوظ
        if 0 <= index < len(paths):
            self.queue._goto_pos(index)
        current = self.queue.current()
        if current:
            self._pending_seek = int(
                self.library.get_setting("last_position", 0))
            self._load_track(current, autoplay=False)
            self._refresh_queue_list()

    def closeEvent(self, event):
        self._save_session()
        if self.library.get_setting("close_to_tray", False) and \
                self._tray is not None and self._tray.isVisible() and \
                not getattr(self, "_quitting", False):
            event.ignore()
            self.hide()
            self._tray.showMessage(
                APP_NAME, "البرنامج شغال في التراي جنب الساعة، "
                "دوس على أيقونته عشان ترجعله.")
            return
        if self._hotkeys is not None:
            self._hotkeys.unregister()
        super().closeEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and \
                self.isMinimized() and \
                self.library.get_setting("minimize_to_tray", True) and \
                self._tray is not None and self._tray.isVisible():
            QTimer.singleShot(0, self.hide)

    def nativeEvent(self, event_type, message):
        # رسائل اختصارات ويندوز العامة WM_HOTKEY
        try:
            if event_type == b"windows_generic_MSG":
                import ctypes.wintypes
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == hotkeys.WM_HOTKEY:
                    action = hotkeys.action_for_hotkey_id(msg.wParam)
                    if action == "toggle":
                        self.toggle_play()
                    elif action == "next":
                        self.play_next(auto=False)
                    elif action == "previous":
                        self.play_previous()
                    return True, 0
        except Exception:
            pass
        return super().nativeEvent(event_type, message)

    # ================= السايدبار والعروض =================
    def refresh_sidebar(self):
        current = self.sidebar.currentItem()
        current_data = current.data(Qt.UserRole) if current else None
        self.sidebar.blockSignals(True)
        self.sidebar.clear()
        hidden = set(self.library.get_setting("hidden_tabs", []))
        entries = [
            ("🎵 كل الأغاني", ("tracks", None), "tracks"),
            ("🎤 الفنانين", ("group", "artist"), "artist"),
            ("💿 الألبومات", ("group", "album"), "album"),
            ("🏷 الأنواع", ("group", "genre"), "genre"),
            ("📁 الفولدرات", ("group", "folder"), "folder"),
            ("♥ المفضلة", ("smart", "favorites"), "favorites"),
            ("🕘 الأخيرة", ("smart", "recent"), "recent"),
            ("🔥 الأكثر تشغيلاً", ("smart", "top"), "top"),
            ("⬇ التنزيلات", ("downloads", None), "downloads"),
            ("📊 إحصائيات السماع", ("stats", None), "stats"),
        ]
        entries = [(label, data) for label, data, key in entries
                   if key not in hidden]
        for label, data in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, data)
            self.sidebar.addItem(item)
        header = QListWidgetItem("— البلاي ليست —")
        header.setFlags(Qt.NoItemFlags)
        self.sidebar.addItem(header)
        for pl in self.library.playlists():
            item = QListWidgetItem("🎧 %s (%d)" % (pl["name"], pl["n"]))
            item.setData(Qt.UserRole, ("playlist", pl["id"]))
            self.sidebar.addItem(item)
        item = QListWidgetItem("⚙ الإعدادات")
        item.setData(Qt.UserRole, ("settings", None))
        self.sidebar.addItem(item)
        if current_data:
            for i in range(self.sidebar.count()):
                if self.sidebar.item(i).data(Qt.UserRole) == current_data:
                    self.sidebar.setCurrentRow(i)
                    break
        self.sidebar.blockSignals(False)

    def _sidebar_changed(self, item, _prev):
        if not item:
            return
        data = item.data(Qt.UserRole)
        if not data:
            return
        kind, value = data
        self.current_view = data
        if kind == "tracks":
            self.show_tracks(self.library.all_tracks(), "كل الأغاني")
        elif kind == "group":
            labels = {"artist": "الفنانين", "album": "الألبومات",
                      "genre": "الأنواع", "folder": "الفولدرات"}
            self.view_title.setText(labels[value])
            self.group_list.clear()
            for name, count in self.library.groups(value):
                label = os.path.basename(name) or name \
                    if value == "folder" else name
                it = QListWidgetItem("%s  (%d)" % (label, count))
                it.setData(Qt.UserRole, (value, name))
                self.group_list.addItem(it)
            self.pages.setCurrentIndex(1)
        elif kind == "smart":
            fn = {"favorites": self.library.favorites,
                  "recent": self.library.recent,
                  "top": self.library.top_played}[value]
            titles = {"favorites": "♥ المفضلة", "recent": "🕘 الأخيرة",
                      "top": "🔥 الأكثر تشغيلاً"}
            self.show_tracks(fn(), titles[value], keep_order=True)
        elif kind == "playlist":
            self.current_playlist_id = value
            name = next((p["name"] for p in self.library.playlists()
                         if p["id"] == value), "بلاي ليست")
            self.view_title.setText("🎧 " + name)
            self.source_tracks = self.library.playlist_tracks(value)
            self._apply_search()
            self.pages.setCurrentIndex(2)
        elif kind == "downloads":
            self.view_title.setText("⬇ التنزيلات")
            self._refresh_dl_path_label()
            self.refresh_downloads()
            self.pages.setCurrentIndex(3)
        elif kind == "settings":
            self.view_title.setText("⚙ الإعدادات")
            self.pages.setCurrentIndex(4)
        elif kind == "stats":
            self.view_title.setText("📊 إحصائيات السماع")
            self.refresh_stats()
            self.pages.setCurrentIndex(6)

    def _group_opened(self, item):
        field, value = item.data(Qt.UserRole)
        tracks = self.library.tracks_where(field, value)
        if field == "album":
            tracks.sort(key=lambda t: (t.get("track_no") or 0,
                                       (t.get("title") or "").lower()))
            self.show_tracks(tracks, "💿 " + value, keep_order=True)
        else:
            label = os.path.basename(value) or value \
                if field == "folder" else value
            self.show_tracks(tracks, label)

    def show_tracks(self, tracks, title, keep_order=False):
        self.view_title.setText(title)
        self.source_tracks = list(tracks)
        self._keep_order = keep_order
        self._apply_search()
        self.pages.setCurrentIndex(0)

    def _apply_search(self):
        query = self.search.text().strip().lower()
        tracks = self.source_tracks
        if query:
            tracks = [t for t in tracks if query in " ".join([
                t.get("title") or "", t.get("artist") or "",
                t.get("album") or "", t.get("genre") or ""]).lower()]
        if not getattr(self, "_keep_order", False) \
                and self.pages.currentIndex() != 2:
            tracks = sort_tracks(tracks, self.sort_combo.currentData())
        self.current_tracks = tracks
        table = self.playlist_table if self.pages.currentIndex() == 2 \
            else self.track_table
        self._fill_table(table, tracks)

    def _fill_table(self, table, tracks):
        table.setRowCount(len(tracks))
        for row, t in enumerate(tracks):
            values = [t.get("title") or "", t.get("artist") or "",
                      t.get("album") or "", fmt_duration(t.get("duration")),
                      "♥" if t.get("favorite") else ""]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, t["path"])
                table.setItem(row, col, item)

    def _sort_changed(self):
        self.library.set_setting("sort", self.sort_combo.currentData())
        self._keep_order = False
        self._apply_search()

    # ================= قائمة الأغنية =================
    def _track_menu(self, table, pos):
        row = table.rowAt(pos.y())
        if row < 0 or row >= len(self.current_tracks):
            return
        track = self.current_tracks[row]
        menu = QMenu(self)
        menu.addAction("▶ شغّل", lambda: self._play_from_table(table, row))
        menu.addAction("⏭ شغّل بعد الحالية",
                       lambda: self._play_next_track(track))
        menu.addAction("➕ ضيف لقائمة التشغيل",
                       lambda: self._add_to_queue(track))
        fav_label = "شيل من المفضلة" if track.get("favorite") \
            else "♥ ضيف للمفضلة"
        menu.addAction(fav_label, lambda: self._toggle_favorite(track))
        sub = menu.addMenu("ضيف لبلاي ليست")
        for pl in self.library.playlists():
            sub.addAction(pl["name"], lambda _=False, pid=pl["id"]:
                          self._add_track_to_playlist(pid, track))
        sub.addAction("بلاي ليست جديدة…",
                      lambda: self._new_playlist_with(track))
        if track.get("album"):
            menu.addAction("ضيف الألبوم كله لبلاي ليست…",
                           lambda: self._album_to_playlist(track))
        selected = self._selected_tracks(table)
        if len(selected) > 1:
            menu.addSeparator()
            menu.addAction("♥ المحدد كله للمفضلة (%d)" % len(selected),
                           lambda: self._bulk_favorite(selected))
            menu.addAction("ضيف المحدد كله لبلاي ليست…",
                           lambda: self._bulk_to_playlist(selected))
            menu.addAction("انسخ مسارات المحدد",
                           lambda: QApplication.clipboard().setText(
                               "\n".join(t["path"] for t in selected)))
        menu.addSeparator()
        menu.addAction("✏ عدّل التاجز…", lambda: self._edit_tags(track))
        menu.addAction("ℹ خصائص الأغنية", lambda: self._properties(track))
        if track.get("artist"):
            menu.addAction("روح للفنان", lambda: self.show_tracks(
                self.library.tracks_where("artist", track["artist"]),
                track["artist"]))
        if track.get("album"):
            menu.addAction("روح للألبوم", lambda: self._group_opened_value(
                "album", track["album"]))
        menu.addAction("📂 افتح فولدر الملف",
                       lambda: webbrowser.open(
                           "file:///" + os.path.dirname(track["path"])))
        menu.addAction("انسخ مسار الملف",
                       lambda: QApplication.clipboard().setText(track["path"]))
        menu.exec(table.viewport().mapToGlobal(pos))

    def _toggle_favorite(self, track):
        self.library.set_favorite(track["path"], not track.get("favorite"))
        track["favorite"] = 0 if track.get("favorite") else 1
        self._apply_search()
        self._update_fav_button()

    def _add_track_to_playlist(self, playlist_id, track):
        self.library.add_to_playlist(playlist_id, [track["path"]])
        self.refresh_sidebar()
        self.statusBar().showMessage("اتضافت للبلاي ليست ✅", 3000)

    def _new_playlist_with(self, track):
        name, ok = QInputDialog.getText(self, "بلاي ليست جديدة", "اسمها إيه؟")
        if ok and name.strip():
            pid = self.library.create_playlist(name.strip())
            self.library.add_to_playlist(pid, [track["path"]])
            self.refresh_sidebar()

    def _album_to_playlist(self, track):
        names = [p["name"] for p in self.library.playlists()]
        name, ok = QInputDialog.getItem(
            self, "ضيف الألبوم لبلاي ليست", "اختار أو اكتب اسم جديد:",
            names, 0, True)
        if ok and name.strip():
            pid = self.library.create_playlist(name.strip())
            paths = [t["path"] for t in
                     self.library.tracks_where("album", track["album"])]
            added = self.library.add_to_playlist(pid, paths)
            self.refresh_sidebar()
            self.statusBar().showMessage(
                "اتضاف %d أغنية من الألبوم ✅" % added, 3000)

    # ================= بلاي ليست =================
    def _new_playlist(self):
        name, ok = QInputDialog.getText(self, "بلاي ليست جديدة", "اسمها إيه؟")
        if ok and name.strip():
            self.library.create_playlist(name.strip())
            self.refresh_sidebar()

    def _rename_playlist(self):
        if not self.current_playlist_id:
            return
        name, ok = QInputDialog.getText(self, "إعادة تسمية", "الاسم الجديد:")
        if ok and name.strip():
            self.library.rename_playlist(self.current_playlist_id, name.strip())
            self.refresh_sidebar()
            self.view_title.setText("🎧 " + name.strip())

    def _delete_playlist(self):
        if not self.current_playlist_id:
            return
        if QMessageBox.question(self, "حذف بلاي ليست",
                                "متأكد؟ الأغاني نفسها مش هتتمسح.") \
                == QMessageBox.Yes:
            self.library.delete_playlist(self.current_playlist_id)
            self.current_playlist_id = None
            self.refresh_sidebar()
            self.show_tracks(self.library.all_tracks(), "كل الأغاني")

    def _selected_playlist_track(self):
        row = self.playlist_table.currentRow()
        if 0 <= row < len(self.current_tracks):
            return self.current_tracks[row]
        return None

    def _move_playlist_item(self, delta):
        track = self._selected_playlist_track()
        if track and self.current_playlist_id:
            if self.library.move_in_playlist(
                    self.current_playlist_id, track["path"], delta):
                self.source_tracks = self.library.playlist_tracks(
                    self.current_playlist_id)
                self._keep_order = True
                self._apply_search()

    def _remove_playlist_item(self):
        track = self._selected_playlist_track()
        if track and self.current_playlist_id:
            self.library.remove_from_playlist(
                self.current_playlist_id, track["path"])
            self.source_tracks = self.library.playlist_tracks(
                self.current_playlist_id)
            self._apply_search()
            self.refresh_sidebar()

    def _import_m3u(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "استيراد بلاي ليست", "", "M3U (*.m3u *.m3u8)")
        if not path:
            return
        paths = m3u.import_m3u(path)
        if not paths:
            QMessageBox.information(
                self, "استيراد M3U", "ملقيتش أغاني موجودة في الملف ده.")
            return
        # نتأكد إن الأغاني في المكتبة الأول
        known = {t["path"] for t in self.library.all_tracks()}
        missing_folders = sorted({os.path.dirname(p) for p in paths
                                  if p not in known})
        if missing_folders:
            self.library.scan_folders(missing_folders)
        name = os.path.splitext(os.path.basename(path))[0]
        pid = self.library.create_playlist(name)
        added = self.library.add_to_playlist(pid, paths)
        self.refresh_sidebar()
        self.statusBar().showMessage(
            "استوردنا %d أغنية في «%s» ✅" % (added, name), 4000)

    def _export_m3u(self):
        if not self.current_playlist_id:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "تصدير بلاي ليست", "playlist.m3u8", "M3U (*.m3u8 *.m3u)")
        if path:
            tracks = self.library.playlist_tracks(self.current_playlist_id)
            m3u.export_m3u(tracks, path)
            self.statusBar().showMessage("اتصدّرت ✅", 3000)

    # ================= الفولدرات والفحص =================
    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "اختار فولدر المزيكا")
        if folder and folder not in self.folders():
            self.folders_list.addItem(folder)
            self.library.set_setting("folders", self.folders())
            self.rescan()

    def _remove_folder(self):
        item = self.folders_list.currentItem()
        if item:
            self.folders_list.takeItem(self.folders_list.row(item))
            self.library.set_setting("folders", self.folders())

    def rescan(self):
        folders = self.folders()
        if not folders:
            QMessageBox.information(self, "فحص المكتبة",
                                    "ضيف فولدر مزيكا الأول.")
            return
        if self._scan_worker and self._scan_worker.isRunning():
            return
        self.statusBar().showMessage("بفحص المكتبة…")
        self._scan_worker = ScanWorker(
            self.library, folders,
            excluded=self.library.get_setting('excluded_folders', []))
        self._scan_worker.progress.connect(
            lambda i, n, p: self.statusBar().showMessage(
                "بفحص %d من %d…" % (i, n)))
        self._scan_worker.done.connect(self._scan_done)
        self._scan_worker.start()

    def _scan_done(self, result):
        msg = "خلص الفحص: %d أغنية (%d جديدة، %d اتشالت)" % (
            result["total"] - len(result["errors"]), result["added"],
            result["removed"])
        if result["errors"]:
            msg += " — %d ملف بايظ اتعدى" % len(result["errors"])
        self.statusBar().showMessage(msg, 6000)
        self.refresh_sidebar()
        kind, _value = self.current_view
        if kind == "tracks":
            self.show_tracks(self.library.all_tracks(), "كل الأغاني")

    # ================= التشغيل =================
    def _play_from_table(self, table, row):
        if not (0 <= row < len(self.current_tracks)):
            return
        paths = [t["path"] for t in self.current_tracks]
        self.queue.set_queue(paths, row)
        self._load_track(self.queue.current(), autoplay=True)
        self._refresh_queue_list()

    def _play_next_track(self, track):
        self.queue.play_next(track["path"])
        self._refresh_queue_list()
        self.statusBar().showMessage("هتشتغل بعد الحالية ⏭", 3000)
        if self.player.playbackState() != QMediaPlayer.PlayingState \
                and self.queue.current() == track["path"]:
            self._load_track(track["path"], autoplay=True)

    def _add_to_queue(self, track):
        self.queue.add(track["path"])
        self._refresh_queue_list()
        self.statusBar().showMessage("اتضافت لقائمة التشغيل ➕", 3000)

    def _load_track(self, path, autoplay=True):
        if not path:
            return
        track = self.library.track(path) or {"path": path, "title":
                                             os.path.basename(path)}
        is_video = os.path.splitext(path)[1].lower() in (
            ".mp4", ".mkv", ".webm", ".mov", ".avi")
        self.video_widget.setVisible(is_video)
        self.big_cover.setVisible(not is_video)
        self.player.setSource(QUrl.fromLocalFile(path))
        self.mini_title.setText(track.get("title") or "")
        self.mini_artist.setText(track.get("artist") or "")
        self.now_title.setText(track.get("title") or "")
        self.now_artist.setText(" — ".join(
            x for x in [track.get("artist"), track.get("album")] if x))
        self.setWindowTitle("%s — %s" % (track.get("title"), APP_NAME))
        cover = lib.cached_cover(self.library.data_dir, path)
        self.accent = lib.dominant_color(cover)
        self._apply_style()
        if cover:
            pix = QPixmap()
            pix.loadFromData(cover)
            if not pix.isNull():
                self.mini_cover.setPixmap(pix.scaled(
                    52, 52, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.big_cover.setPixmap(pix.scaled(
                    340, 340, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            else:
                self.mini_cover.setText("🎵")
                self.big_cover.setText("🎵")
        else:
            self.mini_cover.setPixmap(QPixmap())
            self.mini_cover.setText("🎵")
            self.big_cover.setPixmap(QPixmap())
            self.big_cover.setText("🎵")
        self._update_fav_button()
        self._refresh_queue_list()
        if autoplay:
            self.player.play()
            self.library.record_play(path)
        self._save_session()

    def toggle_play(self):
        if self.player.source().isEmpty():
            if self.current_tracks:
                self._play_from_table(self.track_table, 0)
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def play_next(self, auto=False):
        nxt = self.queue.next(auto=auto)
        if nxt:
            self._load_track(nxt, autoplay=True)
        else:
            self.player.stop()
            self.play_btn.setText("▶")

    def play_previous(self):
        # لو عدينا 3 ثواني، السابق يرجع لأول الأغنية زي المشغلات المعروفة
        if self.player.position() > 3000:
            self.player.setPosition(0)
            return
        prev = self.queue.previous()
        if prev:
            self._load_track(prev, autoplay=True)

    def _on_media_status(self, status):
        if status == QMediaPlayer.EndOfMedia:
            self.play_next(auto=True)
        elif status in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia):
            if self._pending_seek:
                self.player.setPosition(self._pending_seek)
                self._pending_seek = None

    def _on_state(self, state):
        self._refresh_mini()
        self.play_btn.setText(
            "⏸" if state == QMediaPlayer.PlayingState else "▶")

    def _on_position(self, position):
        if not self.seek.isSliderDown():
            self.seek.setValue(position)
        self.time_label.setText(fmt_duration(position / 1000))

    def _on_duration(self, duration):
        self.seek.setRange(0, duration)
        self.duration_label.setText(fmt_duration(duration / 1000))

    def _volume_changed(self, value):
        self.audio.setVolume(value / 100.0)
        self.library.set_setting("volume", value)

    def _shuffle_toggled(self, on):
        self.queue.set_shuffle(on)
        self.library.set_setting("shuffle", on)
        self._refresh_queue_list()

    def _cycle_repeat(self):
        mode = self.queue.cycle_repeat()
        self.repeat_btn.setToolTip(REPEAT_LABELS[mode])
        self.repeat_btn.setText(
            {"off": "🔁", "all": "🔁 الكل", "one": "🔂",
             "stop_after": "⏹ بعدها"}[mode])
        self.library.set_setting("repeat", mode)
        self.statusBar().showMessage(REPEAT_LABELS[mode], 2500)

    def _sleep_menu(self):
        menu = QMenu(self)
        for minutes in (5, 10, 15, 30, 45, 60):
            menu.addAction("بعد %d دقيقة" % minutes,
                           lambda _=False, m=minutes: self._set_sleep(m))
        menu.addAction("إلغاء مؤقت النوم", lambda: self._set_sleep(0))
        menu.exec(self.mapToGlobal(self.rect().bottomRight()))

    def _set_sleep(self, minutes):
        if minutes:
            self._sleep_timer.start(minutes * 60 * 1000)
            self.statusBar().showMessage(
                "🌙 هيقف بعد %d دقيقة" % minutes, 3000)
        else:
            self._sleep_timer.stop()
            self.statusBar().showMessage("اتلغى مؤقت النوم", 3000)

    def _sleep_stop(self):
        self.player.pause()
        self.statusBar().showMessage("🌙 مؤقت النوم وقّف التشغيل", 5000)

    def _update_fav_button(self):
        current = self.queue.current()
        track = self.library.track(current) if current else None
        self.fav_btn.setText("♥" if track and track.get("favorite") else "♡")

    def _toggle_current_favorite(self):
        current = self.queue.current()
        if not current:
            return
        track = self.library.track(current)
        if track:
            self._toggle_favorite(track)

    # ================= قائمة التشغيل =================
    def _refresh_queue_list(self):
        self.queue_list.clear()
        current_pos = self.queue.current_queue_pos()
        for i, path in enumerate(self.queue.ordered_paths()):
            track = self.library.track(path)
            label = track["title"] if track else os.path.basename(path)
            if track and track.get("artist"):
                label += " — " + track["artist"]
            item = QListWidgetItem(("▶ " if i == current_pos else "") + label)
            item.setData(Qt.UserRole, i)
            self.queue_list.addItem(item)
        if current_pos >= 0:
            self.queue_list.setCurrentRow(current_pos)

    def _queue_jump(self, item):
        pos = item.data(Qt.UserRole)
        self.queue._goto_pos(pos)
        self._load_track(self.queue.current(), autoplay=True)

    def _queue_menu(self, pos):
        item = self.queue_list.itemAt(pos)
        if not item:
            return
        qpos = item.data(Qt.UserRole)
        menu = QMenu(self)
        menu.addAction("▶ شغّل", lambda: self._queue_jump(item))
        menu.addAction("⬆ فوق", lambda: self._queue_move(qpos, -1))
        menu.addAction("⬇ تحت", lambda: self._queue_move(qpos, 1))
        menu.addAction("🗑 شيل من القائمة", lambda: self._queue_remove(qpos))
        menu.exec(self.queue_list.viewport().mapToGlobal(pos))

    def _queue_move(self, qpos, delta):
        if self.queue.move(qpos, delta):
            self._refresh_queue_list()

    def _queue_remove(self, qpos):
        was_current = qpos == self.queue.current_queue_pos()
        self.queue.remove_at(qpos)
        self._refresh_queue_list()
        if was_current and self.queue.current():
            self._load_track(self.queue.current(), autoplay=True)
        elif not self.queue.current():
            self.player.stop()

    # ================= التنزيلات =================
    def _make_downloads_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        bar = QHBoxLayout()
        self.dl_url = QLineEdit()
        self.dl_url.setPlaceholderText("الصق رابطاً أو اكتبه")
        self.dl_url.returnPressed.connect(self.fetch_download_info)
        bar.addWidget(self.dl_url, 1)
        paste = QPushButton("📋 لصق")
        paste.clicked.connect(self._paste_and_fetch)
        bar.addWidget(paste)
        fetch = QPushButton("هات المعلومات")
        fetch.clicked.connect(self.fetch_download_info)
        bar.addWidget(fetch)
        layout.addLayout(bar)

        info_row = QHBoxLayout()
        self.dl_thumb = QLabel("⬇")
        self.dl_thumb.setFixedSize(160, 90)
        self.dl_thumb.setAlignment(Qt.AlignCenter)
        info_row.addWidget(self.dl_thumb)
        info_col = QVBoxLayout()
        self.dl_title = QLabel("الصق لينك يوتيوب أو غيره وهنزّلهولك")
        self.dl_title.setWordWrap(True)
        self.dl_title.setObjectName("miniTitle")
        info_col.addWidget(self.dl_title)
        self.dl_meta = QLabel("")
        self.dl_meta.setWordWrap(True)
        info_col.addWidget(self.dl_meta)
        choice_row = QHBoxLayout()
        self.dl_format = QComboBox()
        choice_row.addWidget(self.dl_format, 1)
        self.dl_button = QPushButton("⬇ نزّل")
        self.dl_button.setEnabled(False)
        self.dl_button.clicked.connect(self.start_download)
        choice_row.addWidget(self.dl_button)
        info_col.addLayout(choice_row)
        info_row.addLayout(info_col, 1)
        layout.addLayout(info_row)

        path_row = QHBoxLayout()
        self.dl_path_label = QLabel("")
        self.dl_path_label.setWordWrap(True)
        self.dl_path_label.setObjectName("dlPath")
        path_row.addWidget(self.dl_path_label, 1)
        self.dl_open_folder_btn = QPushButton("📂 افتح فولدر التحميل")
        self.dl_open_folder_btn.clicked.connect(self._open_download_folder)
        path_row.addWidget(self.dl_open_folder_btn)
        layout.addLayout(path_row)
        self.dl_format.currentIndexChanged.connect(
            lambda _i: self._refresh_dl_path_label())

        ffmpeg_row = QHBoxLayout()
        self.dl_ffmpeg_label = QLabel("")
        self.dl_ffmpeg_label.setWordWrap(True)
        ffmpeg_row.addWidget(self.dl_ffmpeg_label, 1)
        self.dl_ffmpeg_button = QPushButton(
            "⬇ نزّل أداة الدمج ffmpeg (مرة واحدة، حوالي %d ميجا)"
            % downloader.FFMPEG_DOWNLOAD_SIZE_MB)
        self.dl_ffmpeg_button.clicked.connect(
            lambda: self._start_ffmpeg_download())
        ffmpeg_row.addWidget(self.dl_ffmpeg_button)
        layout.addLayout(ffmpeg_row)

        self.dl_progress = QProgressBar()
        self.dl_progress.setRange(0, 100)
        self.dl_progress.hide()
        layout.addWidget(self.dl_progress)
        self.dl_status = QLabel("")
        self.dl_status.setWordWrap(True)
        layout.addWidget(self.dl_status)

        queue_row = QHBoxLayout()
        add_queue = QPushButton("➕ ضيف اللينك/اللينكات لقائمة الانتظار")
        add_queue.clicked.connect(self._add_links_to_queue)
        queue_row.addWidget(add_queue)
        import_pl = QPushButton("🎧 استورد بلاي ليست يوتيوب وحمّلها")
        import_pl.clicked.connect(self._import_youtube_playlist)
        queue_row.addWidget(import_pl)
        clear_q = QPushButton("نضّف اللي خلص من الانتظار")
        clear_q.clicked.connect(self._clear_finished_queue)
        queue_row.addWidget(clear_q)
        queue_row.addStretch(1)
        layout.addLayout(queue_row)
        self.queue_list_widget = QListWidget()
        self.queue_list_widget.setMaximumHeight(110)
        layout.addWidget(self.queue_list_widget)

        hist_row = QHBoxLayout()
        hist_row.addWidget(QLabel("<b>سجل التنزيلات</b>"), 1)
        clear = QPushButton("امسح السجل")
        clear.clicked.connect(self._clear_downloads)
        hist_row.addWidget(clear)
        layout.addLayout(hist_row)
        self.downloads_list = QListWidget()
        self.downloads_list.itemDoubleClicked.connect(self._download_opened)
        self.downloads_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.downloads_list.customContextMenuRequested.connect(
            self._download_menu)
        layout.addWidget(self.downloads_list, 1)
        return page



    # ================= مسارات التحميل (مش على C) =================
    def _init_download_dirs(self):
        """يحدد مسارات التحميل: اختيار المستخدم المحفوظ يفضل، وإلا
        أول قرص غير C فيه مساحة (SonaDownloads)، وإلا needs_choice
        ومفيش أي تحميل صامت على C."""
        saved_video = self.library.get_setting("dl_video_dir", "") or ""
        saved_audio = self.library.get_setting("dl_audio_dir", "") or ""
        saved_ffmpeg = self.library.get_setting("dl_ffmpeg_dir", "") or ""
        auto = bool(self.library.get_setting("dl_dirs_auto", False))
        if auto and saved_video and paths.is_windows() and \
                not os.path.isdir(os.path.splitdrive(saved_video)[0] + "\\"):
            # القرص اللي اخترناه تلقائياً اختفى: نعيد الاختيار
            saved_video = saved_audio = saved_ffmpeg = ""
        result = paths.resolve_download_dirs(
            saved_video, saved_audio, saved_ffmpeg)
        self._dl_needs_choice = result["needs_choice"]
        self._dl_root = result["root"]
        self._dl_ffmpeg_dir = result["ffmpeg_dir"]
        if hasattr(self, "dl_video_dir"):
            self.dl_video_dir.setText(result["video_dir"])
            self.dl_audio_dir.setText(result["audio_dir"])
        if result["auto"] and not self._dl_needs_choice:
            # نثبّت الاختيار التلقائي عشان ما يتنقلش كل مرة،
            # ونعلّم إنه تلقائي عشان لو القرص اختفى نعيد الاختيار
            self.library.set_setting("dl_video_dir", result["video_dir"])
            self.library.set_setting("dl_audio_dir", result["audio_dir"])
            self.library.set_setting("dl_ffmpeg_dir", result["ffmpeg_dir"])
            self.library.set_setting("dl_dirs_auto", True)
        self._refresh_dl_path_label()
        return result

    def _current_dl_target_dir(self, choice=None):
        choice = choice or (self.dl_format.currentData()
                            if hasattr(self, "dl_format") else None)
        if choice and choice.get("kind") in ("audio", "mp3"):
            return self.dl_audio_dir.text().strip()
        return self.dl_video_dir.text().strip()

    def _refresh_dl_path_label(self):
        if not hasattr(self, "dl_path_label"):
            return
        if getattr(self, "_dl_needs_choice", False):
            self.dl_path_label.setText(
                "📂 مسار التحميل لسه مش متحدد: ملقيتش قرص غير C، "
                "والتحميل مش هيروح C في صمت. دوس «نزّل» أو اختار "
                "فولدر من الإعدادات وهيتحفظ اختيارك.")
            return
        target = self._current_dl_target_dir()
        ffmpeg_dir = self._ffmpeg_dir() if hasattr(self, "_dl_ffmpeg_dir") \
            else ""
        text = "📂 هيتحمّل في: %s" % (target or "—")
        if ffmpeg_dir:
            text += "\n🧩 أداة الدمج ffmpeg مكانها: %s" % ffmpeg_dir
        self.dl_path_label.setText(text)

    def ensure_download_dirs(self, interactive=True):
        """يتأكد إن مسار التحميل متحدد قبل أي تحميل. لو مفيش غير C
        يطلب من المستخدم يختار فولدر أول مرة ويحفظه. True لو جاهز."""
        if not getattr(self, "_dl_needs_choice", False) and \
                self.dl_video_dir.text().strip():
            return True
        if not interactive:
            return False
        QMessageBox.information(
            self, "اختار فولدر التحميل",
            "ملقيتش قرص غير C على جهازك، والتحميلات مش هتروح على C "
            "وتاكل مساحته من غير ما تعرف.\n\n"
            "اختار فولدر للتحميلات (يفضّل على قرص تاني لو عندك)، "
            "وهعمل جواه Video وAudio وأداة الدمج، وأحفظ اختيارك "
            "للمرات الجاية.")
        folder = QFileDialog.getExistingDirectory(
            self, "اختار فولدر التحميلات")
        if not folder:
            self.dl_status.setText(
                "⚠ التحميل واقف لحد ما تختار فولدر التحميلات.")
            return False
        result = paths.dirs_under_root(folder)
        self._dl_needs_choice = False
        self._dl_root = result["root"]
        self._dl_ffmpeg_dir = result["ffmpeg_dir"]
        self.dl_video_dir.setText(result["video_dir"])
        self.dl_audio_dir.setText(result["audio_dir"])
        self.library.set_setting("dl_video_dir", result["video_dir"])
        self.library.set_setting("dl_audio_dir", result["audio_dir"])
        self.library.set_setting("dl_ffmpeg_dir", result["ffmpeg_dir"])
        self.library.set_setting("dl_dirs_auto", False)
        self._refresh_dl_path_label()
        self._refresh_ffmpeg_ui()
        return True

    def _open_download_folder(self):
        folder = getattr(self, "_last_download_path", "") or \
            self._current_dl_target_dir()
        if folder and os.path.isfile(folder):
            folder = os.path.dirname(folder)
        if folder:
            os.makedirs(folder, exist_ok=True)
            webbrowser.open("file:///" + folder.replace("\\", "/"))

    def _dynamic_accent_toggled(self, on):
        self.library.set_setting("dynamic_accent", bool(on))
        self._apply_style()

    # ================= أداة الدمج ffmpeg =================
    def _ffmpeg_dir(self):
        return getattr(self, "_dl_ffmpeg_dir", "") or ""

    def _ffmpeg_ready(self):
        return downloader.ffmpeg_available(
            self.library.data_dir, self._ffmpeg_dir() or None)

    def _refresh_ffmpeg_ui(self):
        """يحدّث نصوص/زرار أداة الدمج في الإعدادات والتنزيلات."""
        ready = self._ffmpeg_ready()
        if ready:
            where = downloader.ffmpeg_path(
                self.library.data_dir, self._ffmpeg_dir() or None) or ""
            text = ("✅ أداة الدمج ffmpeg جاهزة (%s): جودات الفيديو "
                    "العالية والتحويل لـMP3 متاحين في قسم التنزيلات."
                    % where)
        else:
            text = ("ℹ️ أداة الدمج ffmpeg لسه ما نزلتش. جودات الفيديو "
                    "العالية وMP3 ظاهرين في قسم التنزيلات، واختيار أي "
                    "واحدة فيهم هينزّل الأداة مرة واحدة (حوالي %d ميجا "
                    "من %s) وبعدين يكمل التحميل. لحد ما تنزل، الصوت "
                    "والفيديو 360p شغالين على طول."
                    % (downloader.FFMPEG_DOWNLOAD_SIZE_MB,
                       downloader.FFMPEG_SOURCE_NAME))
            if self._ffmpeg_dir():
                text += " هتتحفظ في: %s" % self._ffmpeg_dir()
        if hasattr(self, "ffmpeg_label"):
            self.ffmpeg_label.setText(text)
        if hasattr(self, "dl_ffmpeg_label"):
            self.dl_ffmpeg_label.setText(text)
            self.dl_ffmpeg_button.setVisible(not ready)
            self.dl_ffmpeg_button.setEnabled(
                not (self._ffmpeg_worker
                     and self._ffmpeg_worker.isRunning()))

    def _start_ffmpeg_download(self, pending=None):
        """ينزّل أداة الدمج في الخلفية؛ pending = (url, choice, info)
        تحميل مستني الأداة ويبدأ لوحده بعد ما تجهز."""
        if self._ffmpeg_ready():
            if pending:
                self.start_download(*pending)
            return
        if not self.ensure_download_dirs():
            return
        if self._ffmpeg_worker and self._ffmpeg_worker.isRunning():
            if pending:
                self._pending_after_ffmpeg = pending
            return
        self._pending_after_ffmpeg = pending
        self.dl_progress.setValue(0)
        self.dl_progress.show()
        self.dl_button.setEnabled(False)
        self.dl_ffmpeg_button.setEnabled(False)
        self.dl_status.setText(
            "بنزّل أداة الدمج ffmpeg (مرة واحدة، حوالي %d ميجا)…"
            % downloader.FFMPEG_DOWNLOAD_SIZE_MB)
        self._ffmpeg_worker = FfmpegWorker(
            self.library.data_dir, self._ffmpeg_dir())
        self._ffmpeg_worker.progress.connect(self._download_progress)
        self._ffmpeg_worker.done.connect(self._ffmpeg_done)
        self._ffmpeg_worker.failed.connect(self._ffmpeg_failed)
        self._ffmpeg_worker.start()

    def _ffmpeg_done(self, _path):
        self.dl_progress.hide()
        self._refresh_ffmpeg_ui()
        # الليبلات تتحدث (الجودات بقت جاهزة) من غير إعادة جلب معلومات
        if self._dl_info:
            self._render_dl_options()
        pending = self._pending_after_ffmpeg
        self._pending_after_ffmpeg = None
        if pending:
            self.dl_status.setText("✅ أداة الدمج جاهزة، ببدأ التحميل…")
            self.start_download(*pending)
        else:
            self.dl_button.setEnabled(bool(self._dl_options))
            self.dl_status.setText(
                "✅ أداة الدمج جاهزة، اختار الجودة ودوس نزّل")

    def _ffmpeg_failed(self, message):
        self.dl_progress.hide()
        self._pending_after_ffmpeg = None
        self._refresh_ffmpeg_ui()
        self.dl_button.setEnabled(bool(self._dl_options))
        self.dl_status.setText(
            "⚠ " + message + " تقدر تنزّل صوت أو فيديو 360p دلوقتي، "
            "أو تدوس زرار أداة الدمج وتحاول تاني.")

    def _show_unexpected_error(self, message, log_path):
        text = ("حصل خطأ غير متوقع والبرنامج لسه شغال، ما قفلش.\n\n"
                + (message or ""))
        if log_path:
            text += ("\n\nالتفاصيل اتكتبت في سجل الأخطاء:\n" + log_path)
        QMessageBox.warning(self, "خطأ غير متوقع", text)

    def _paste_and_fetch(self):
        text = QApplication.clipboard().text()
        if text:
            self.dl_url.setText(downloader.extract_url(text))
            self.fetch_download_info()

    def fetch_download_info(self):
        url = downloader.extract_url(self.dl_url.text())
        if not url.startswith("http"):
            QMessageBox.information(self, "التنزيلات",
                                    "الصق لينك صحيح الأول.")
            return
        self.dl_url.setText(url)
        self.dl_status.setText("بجيب معلومات الفيديو…")
        self.dl_button.setEnabled(False)
        self._fetch_worker = FetchInfoWorker(url)
        self._fetch_worker.done.connect(self._download_info_ready)
        self._fetch_worker.failed.connect(
            lambda msg: self.dl_status.setText("⚠ " + msg))
        self._fetch_worker.start()

    def _render_dl_options(self):
        """يعرض خيارات التحميل من المعلومات الحالية (بيتعاد بعد ما
        أداة الدمج تجهز عشان الليبلات تتحدث من غير إعادة جلب)."""
        if not self._dl_info:
            return
        current = self.dl_format.currentData() or {}
        self._dl_options = downloader.format_options(
            self._dl_info, have_ffmpeg=self._ffmpeg_ready())
        self.dl_format.clear()
        for option in self._dl_options:
            self.dl_format.addItem(option["label"], option)
        # نرجع لنفس الاختيار لو لسه موجود
        self._refresh_dl_path_label()
        for i, option in enumerate(self._dl_options):
            if option["id"] == current.get("id") and \
                    option["kind"] == current.get("kind"):
                self.dl_format.setCurrentIndex(i)
                break

    def _download_info_ready(self, info, thumb):
        self._dl_info = info
        self.dl_title.setText(info["title"])
        meta = " · ".join(x for x in [
            info.get("channel"),
            fmt_duration(info.get("duration")) if info.get("duration") else "",
            info.get("extractor")] if x)
        if not self._ffmpeg_ready():
            meta += ("  |  الجودات العالية محتاجة أداة الدمج — اختيارها "
                     "هينزّلها مرة واحدة، أو اختار 360p/صوت على طول")
        self.dl_meta.setText(meta)
        if thumb:
            pix = QPixmap()
            pix.loadFromData(thumb)
            if not pix.isNull():
                self.dl_thumb.setPixmap(pix.scaled(
                    160, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self._render_dl_options()
        self._refresh_ffmpeg_ui()
        # الافتراضي: أعلى فيديو، أو صوت لو مفيش فيديو
        self.dl_button.setEnabled(bool(self._dl_options))
        self.dl_status.setText(
            "اختار الصيغة ودوس نزّل" if self._dl_options
            else "⚠ ملقيتش صيغ قابلة للتنزيل في اللينك ده")

    def _download_settings(self):
        return {
            "video_dir": self.dl_video_dir.text().strip(),
            "audio_dir": self.dl_audio_dir.text().strip(),
            "rate_limit_kbps": self.library.get_setting("dl_rate_kbps", 0),
            "proxy": self.library.get_setting("dl_proxy", ""),
            "subtitles": bool(self.library.get_setting("dl_subtitles", False)),
            "subtitle_langs": self.library.get_setting(
                "dl_subtitle_langs", "ar,en"),
            "extra_args": self.library.get_setting("dl_extra_args", ""),
            "ffmpeg_location": downloader.ffmpeg_path(
                self.library.data_dir, self._ffmpeg_dir() or None) or "",
        }

    def start_download(self, url=None, choice=None, info=None):
        url = url or (self._dl_info or {}).get("webpage_url") \
            or self.dl_url.text().strip()
        choice = choice or self.dl_format.currentData()
        if not url or not choice:
            return
        if self._download_worker and self._download_worker.isRunning():
            QMessageBox.information(self, "التنزيلات",
                                    "فيه تنزيل شغال، استنى يخلص.")
            return
        if not self.ensure_download_dirs():
            return
        if choice.get("needs_ffmpeg") and not self._ffmpeg_ready():
            # الجودة دي محتاجة دمج: نزّل الأداة مرة واحدة الأول،
            # والتحميل يبدأ لوحده بعدها
            self._start_ffmpeg_download(
                pending=(url, choice, info or self._dl_info or {}))
            return
        self._pending_download = (url, choice, info or self._dl_info or {})
        self.dl_progress.setValue(0)
        self.dl_progress.show()
        self.dl_button.setEnabled(False)
        self._download_worker = DownloadWorker(
            url, choice, self._download_settings())
        self._download_worker.progress.connect(self._download_progress)
        self._download_worker.done.connect(self._download_done)
        self._download_worker.failed.connect(self._download_failed)
        self._download_worker.start()

    def _download_progress(self, pct, text):
        self.dl_progress.setValue(pct)
        self.dl_status.setText(text)

    def _download_done(self, path):
        url, choice, info = self._pending_download
        size = os.path.getsize(path) if os.path.isfile(path) else 0
        self.library.add_download({
            "url": url, "title": info.get("title") or
            os.path.splitext(os.path.basename(path))[0],
            "channel": info.get("channel", ""), "kind": choice["kind"],
            "quality": choice["label"], "ext": choice.get("ext", ""),
            "size": size, "path": path,
            "thumbnail": info.get("thumbnail", ""), "status": "done"})
        self.dl_progress.hide()
        self.dl_button.setEnabled(True)
        self._last_download_path = path
        self.dl_status.setText("✅ اتنزّل في: " + path)
        self._refresh_dl_path_label()
        self.refresh_downloads()
        # الأغنية تدخل المكتبة لوحدها
        if os.path.splitext(path)[1].lower() in lib.AUDIO_EXTS:
            folder = os.path.dirname(path)
            folders = self.folders()
            if folder not in folders:
                self.folders_list.addItem(folder)
                self.library.set_setting("folders", self.folders())
                self._update_watcher()
            self.rescan()

    def _download_failed(self, message):
        self.dl_progress.hide()
        self.dl_button.setEnabled(True)
        self.dl_status.setText("⚠ التنزيل فشل: " + message)

    def refresh_downloads(self):
        self.downloads_list.clear()
        today = datetime.date.today()
        last_day = None
        for record in self.library.downloads():
            day = datetime.date.fromtimestamp(record["created_at"])
            if day != last_day:
                label = "اليوم" if day == today else \
                    "امبارح" if day == today - datetime.timedelta(days=1) \
                    else day.isoformat()
                header = QListWidgetItem("— %s —" % label)
                header.setFlags(Qt.NoItemFlags)
                self.downloads_list.addItem(header)
                last_day = day
            size_mb = (record.get("size") or 0) / 1048576.0
            exists = os.path.isfile(record.get("path") or "")
            text = "▶ %s\n%s · %s · %.0f م.ب · %s\n📂 %s" % (
                record.get("title") or "", record.get("channel") or "",
                (record.get("ext") or "").upper(), size_mb,
                "محفوظ" if exists else "الملف اتمسح",
                record.get("path") or "")
            item = QListWidgetItem(text)
            item.setToolTip(record.get("path") or "")
            item.setData(Qt.UserRole, record)
            self.downloads_list.addItem(item)

    def _download_opened(self, item):
        record = item.data(Qt.UserRole)
        if record and os.path.isfile(record.get("path") or ""):
            self.queue.set_queue([record["path"]], 0)
            self._load_track(record["path"], autoplay=True)
            self.pages.setCurrentIndex(5)

    def _download_menu(self, pos):
        item = self.downloads_list.itemAt(pos)
        if not item or not item.data(Qt.UserRole):
            return
        record = item.data(Qt.UserRole)
        menu = QMenu(self)
        menu.addAction("▶ شغّل", lambda: self._download_opened(item))
        menu.addAction("📂 افتح الفولدر", lambda: webbrowser.open(
            "file:///" + os.path.dirname(record.get("path") or "")))
        menu.addAction("📋 انسخ مسار الملف", lambda:
                       QApplication.clipboard().setText(
                           record.get("path") or ""))
        menu.addAction("شيل من السجل (الملف يفضل)", lambda: (
            self.library.delete_download(record["id"]),
            self.refresh_downloads()))
        menu.exec(self.downloads_list.viewport().mapToGlobal(pos))

    def _clear_downloads(self):
        if QMessageBox.question(
                self, "مسح السجل",
                "هنمسح سجل التنزيلات بس، الملفات هتفضل. متأكد؟") \
                == QMessageBox.Yes:
            self.library.clear_downloads()
            self.refresh_downloads()

    # ================= إعدادات التنزيل والقنوات =================
    def _pick_dir(self, edit, key):
        folder = QFileDialog.getExistingDirectory(self, "اختار الفولدر")
        if folder:
            edit.setText(folder)
            self.library.set_setting(key, folder)
            self.library.set_setting("dl_dirs_auto", False)
            self._dl_needs_choice = False
            self._refresh_dl_path_label()

    def _dl_dir_edited(self, edit, key):
        self.library.set_setting(key, edit.text().strip())
        self.library.set_setting("dl_dirs_auto", False)
        if edit.text().strip():
            self._dl_needs_choice = False
        self._refresh_dl_path_label()

    def _dl_rate_changed(self):
        text = self.dl_rate.text().strip()
        try:
            value = int(text) if text else 0
        except ValueError:
            value = 0
            self.dl_rate.setText("")
        self.library.set_setting("dl_rate_kbps", value)

    def refresh_channels(self):
        self.channels_list.clear()
        for channel in self.library.followed_channels():
            item = QListWidgetItem("📺 %s — %s" % (channel["name"],
                                                   channel["url"]))
            item.setData(Qt.UserRole, channel)
            self.channels_list.addItem(item)

    def _add_channel(self):
        url, ok = QInputDialog.getText(
            self, "تابع قناة", "لينك القناة (يوتيوب أو غيره):")
        if ok and url.strip().startswith("http"):
            self.library.add_channel("", url.strip())
            self.refresh_channels()
            self.statusBar().showMessage(
                "اتضافت القناة، أول فحص هيسجل أحدث فيديو بس", 4000)

    def _remove_channel(self):
        item = self.channels_list.currentItem()
        if item:
            self.library.delete_channel(item.data(Qt.UserRole)["id"])
            self.refresh_channels()

    def check_channels(self):
        channels = self.library.followed_channels()
        if not channels:
            self.statusBar().showMessage("مفيش قنوات متابَعة لسه", 3000)
            return
        if self._channel_worker and self._channel_worker.isRunning():
            return
        self.statusBar().showMessage("بفحص القنوات المتابَعة…")
        self._channel_worker = ChannelCheckWorker(channels)
        self._channel_worker.found.connect(self._channel_new_video)
        self._channel_worker.finished_all.connect(
            lambda n: self._channels_checked(channels, n))
        self._channel_worker.start()

    def _channel_new_video(self, channel, video):
        self.statusBar().showMessage(
            "📺 فيديو جديد من %s: %s — بنزّله صوت" % (
                channel["name"], video["title"]), 6000)
        choice = {"id": "bestaudio/best", "kind": "audio",
                  "label": "🎵 صوت بس", "ext": "", "needs_ffmpeg": False}
        self.start_download(url=video["url"], choice=choice,
                            info={"title": video["title"],
                                  "channel": channel["name"]})

    def _channels_checked(self, channels, count):
        for channel in channels:
            if channel.get("_seen_id"):
                self.library.set_channel_last_video(
                    channel["id"], channel["_seen_id"])
        if not count:
            self.statusBar().showMessage("مفيش فيديوهات جديدة", 3000)

    # ================= مكتبة: استبعاد/مراقبة/مظهر =================
    def _add_excluded(self):
        folder = QFileDialog.getExistingDirectory(
            self, "اختار فولدر يستبعد من المكتبة")
        if folder:
            excluded = self.library.get_setting("excluded_folders", [])
            if folder not in excluded:
                excluded.append(folder)
                self.library.set_setting("excluded_folders", excluded)
                self.excluded_list.addItem(folder)
                self.rescan()

    def _remove_excluded(self):
        item = self.excluded_list.currentItem()
        if item:
            excluded = [f for f in
                        self.library.get_setting("excluded_folders", [])
                        if f != item.text()]
            self.library.set_setting("excluded_folders", excluded)
            self.excluded_list.takeItem(self.excluded_list.row(item))
            self.rescan()

    def _auto_watch_toggled(self, on):
        self.library.set_setting("auto_watch", on)
        self._update_watcher()

    def _update_watcher(self):
        for path in self._watcher.directories():
            self._watcher.removePath(path)
        if self.library.get_setting("auto_watch", True):
            for folder in self.folders():
                if os.path.isdir(folder):
                    self._watcher.addPath(folder)

    def _theme_changed(self):
        self.library.set_setting("theme", self.theme_combo.currentData())
        self._apply_style()

    def _tab_visibility(self, key, visible):
        hidden = set(self.library.get_setting("hidden_tabs", []))
        if visible:
            hidden.discard(key)
        else:
            hidden.add(key)
        self.library.set_setting("hidden_tabs", sorted(hidden))
        self.refresh_sidebar()

    def _startup_tasks(self):
        try:
            if backup_mod.backup_due(self.library):
                path = backup_mod.scheduled_backup(self.library)
                self.statusBar().showMessage(
                    "💾 اتعملت نسخة احتياطية مجدولة: " + path, 5000)
        except Exception:
            pass
        if self.library.get_setting("channels_auto", True) and \
                self.library.followed_channels():
            self.check_channels()


    # ================= تراي / مصغر / اختصارات عامة =================
    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return
        icon_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets", "icon.png")
        icon = QIcon(icon_path) if os.path.isfile(icon_path) else \
            self.style().standardIcon(QStyle.SP_MediaPlay)
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip(APP_NAME)
        menu = QMenu(self)
        menu.addAction("افتح البرنامج", self._show_from_tray)
        menu.addAction("▶/⏸ تشغيل/إيقاف", self.toggle_play)
        menu.addAction("⏭ اللي بعدها",
                       lambda: self.play_next(auto=False))
        menu.addAction("⏮ اللي قبلها", self.play_previous)
        menu.addSeparator()
        menu.addAction("اقفل خالص", self._quit_from_tray)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(
            lambda reason: self._show_from_tray()
            if reason == QSystemTrayIcon.DoubleClick else None)
        self._tray.show()

    def _show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self):
        self._quitting = True
        self.close()
        QApplication.quit()

    def toggle_mini_player(self):
        if self._mini is None:
            self._mini = MiniPlayer(self)
        if self._mini.isVisible():
            self._mini.hide()
        else:
            self._refresh_mini()
            self._mini.show()
            self._mini.raise_()

    def _refresh_mini(self):
        if self._mini is None:
            return
        current = self.queue.current()
        track = self.library.track(current) if current else None
        playing = self.player.playbackState() == \
            QMediaPlayer.PlayingState
        self._mini.refresh(
            (track or {}).get("title") or self.mini_title.text(),
            (track or {}).get("artist") or "", playing)

    def _setup_hotkeys(self):
        if not self.library.get_setting("global_hotkeys", True):
            return
        if not hotkeys.is_windows():
            return
        try:
            self._hotkeys = hotkeys.GlobalHotkeys(int(self.winId()))
            registered = self._hotkeys.register()
            if registered:
                self.statusBar().showMessage(
                    "⌨ الاختصارات العامة شغالة: Ctrl+Alt+Space/الأسهم",
                    4000)
        except Exception:
            self._hotkeys = None

    def _hotkeys_toggled(self, on):
        self.library.set_setting("global_hotkeys", bool(on))
        if on:
            self._setup_hotkeys()
        elif self._hotkeys is not None:
            self._hotkeys.unregister()
            self._hotkeys = None

    # ================= إحصائيات =================
    def _make_stats_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.stats_label = QLabel("")
        self.stats_label.setWordWrap(True)
        layout.addWidget(self.stats_label)
        layout.addWidget(QLabel("<b>تشغيلات آخر 7 أيام</b>"))
        self.stats_chart = StatsChart()
        layout.addWidget(self.stats_chart)
        refresh = QPushButton("🔄 حدّث الإحصائيات")
        refresh.clicked.connect(self.refresh_stats)
        layout.addWidget(refresh)
        layout.addStretch(1)
        return page

    def refresh_stats(self):
        stats = self.library.listening_stats()
        hours = stats["estimated_seconds"] / 3600.0
        self.stats_label.setText(
            "🎵 أغاني في المكتبة: %d\n"
            "▶ مرات التشغيل كلها: %d\n"
            "⏱ وقت سماع تقديري: %.1f ساعة\n"
            "🎤 أكتر فنان: %s (%d مرة)\n"
            "🔥 أكتر أغنية: %s (%d مرة)\n"
            "♥ المفضلة: %d"
            % (stats["total_tracks"], stats["total_plays"], hours,
               stats["top_artist"] or "—", stats["top_artist_plays"],
               stats["top_track"] or "—", stats["top_track_plays"],
               stats["favorites"]))
        self.stats_chart.set_data(stats["per_day"])

    # ================= بلاي ليست ذكية =================
    def _new_smart_playlist(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("بلاي ليست ذكية")
        form = QFormLayout(dialog)
        name = QLineEdit()
        artist = QLineEdit()
        genre = QLineEdit()
        year_from = QLineEdit()
        year_to = QLineEdit()
        not_played = QLineEdit()
        min_plays = QLineEdit()
        limit = QLineEdit("50")
        form.addRow("الاسم", name)
        form.addRow("فنان (جزء من الاسم)", artist)
        form.addRow("نوع", genre)
        form.addRow("سنة من", year_from)
        form.addRow("سنة لحد", year_to)
        form.addRow("ما اتسمعتش من كام يوم", not_played)
        form.addRow("اتسمعت على الأقل كام مرة", min_plays)
        form.addRow("أقصى عدد", limit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.Accepted or not name.text().strip():
            return
        def num(edit):
            try:
                return int(edit.text()) if edit.text().strip() else 0
            except ValueError:
                return 0
        rules = {"artist": artist.text().strip(),
                 "genre": genre.text().strip(),
                 "year_from": num(year_from), "year_to": num(year_to),
                 "not_played_days": num(not_played),
                 "min_plays": num(min_plays), "limit": num(limit),
                 "sort": "plays"}
        _pid, count = self.library.create_smart_playlist(
            name.text().strip(), rules)
        self.refresh_sidebar()
        QMessageBox.information(
            self, "بلاي ليست ذكية",
            "اتعملت «%s» وفيها %d أغنية حسب القواعد. "
            "زرار «حدّث الذكية» بيعيد تطبيق القواعد بعدين."
            % (name.text().strip(), count))

    def _refresh_smart_playlist(self):
        if not self.current_playlist_id:
            QMessageBox.information(
                self, "بلاي ليست ذكية",
                "افتح بلاي ليست ذكية الأول من السايدبار.")
            return
        count = self.library.refresh_smart_playlist(
            self.current_playlist_id)
        if count is None:
            QMessageBox.information(
                self, "بلاي ليست ذكية",
                "البلاي ليست دي مش ذكية (مفيش قواعد محفوظة ليها).")
            return
        self.source_tracks = self.library.playlist_tracks(
            self.current_playlist_id)
        self._apply_search()
        self.statusBar().showMessage(
            "⚡ اتحدثت البلاي ليست الذكية: %d أغنية" % count, 4000)

    # ================= مكررات =================
    def _show_duplicates(self):
        groups = self.library.find_duplicates()
        if not groups:
            QMessageBox.information(
                self, "أغاني مكررة", "مفيش أغاني مكررة في المكتبة 🎉")
            return
        lines = []
        extras = []
        for group in groups:
            keep = group["keep"]
            lines.append("• %s — %s (هنخلي: %s)" % (
                keep.get("title") or "", keep.get("artist") or "",
                keep["path"]))
            for extra in group["extras"]:
                lines.append("    زيادة: %s" % extra["path"])
                extras.append(extra)
        dest_root = os.path.join(
            self._dl_root or os.path.expanduser("~"), "SonaDuplicates")
        answer = QMessageBox.question(
            self, "أغاني مكررة",
            "لقينا %d مجموعة مكررة، والزيادة %d ملف.\n\n%s\n\n"
            "أنقل الزيادة لفولدر المكررات (مش حذف نهائي):\n%s"
            % (len(groups), len(extras), "\n".join(lines[:30]),
               dest_root))
        if answer != QMessageBox.Yes:
            return
        moved = self.library.move_duplicates(extras, dest_root)
        self.show_tracks(self.library.all_tracks(), "كل الأغاني")
        QMessageBox.information(
            self, "أغاني مكررة",
            "اتنقل %d ملف زيادة لفولدر المكررات:\n%s\n"
            "تقدر تراجعهم وتمسحهم بنفسك وقت ما تحب."
            % (len(moved), dest_root))

    # ================= قائمة انتظار التحميل =================
    def _queue_preference(self):
        choice = self.dl_format.currentData() or {}
        if choice.get("kind") in ("audio", "mp3"):
            return {"kind": choice["kind"]}
        return {"kind": "video", "height": choice.get("height") or 0}

    def _refresh_queue_list(self):
        self.queue_list_widget.clear()
        icons = {"waiting": "⏳", "downloading": "⬇",
                 "done": "✅", "failed": "⚠"}
        for job in self.download_queue.jobs:
            text = "%s %s" % (icons.get(job["status"], ""),
                              job["title"] or job["url"])
            if job["status"] == "done":
                text += "\n📂 " + job["path"]
            elif job["status"] == "failed":
                text += "\n" + job["error"]
            self.queue_list_widget.addItem(text)
        counts = self.download_queue.counts()
        if self.download_queue.jobs:
            self.dl_status.setText(
                "قائمة الانتظار: %d مستني، %d بيتحمّل، %d خلص، %d فشل"
                % (counts["waiting"], counts["downloading"],
                   counts["done"], counts["failed"]))

    def _add_links_to_queue(self):
        urls = downloader.extract_urls(self.dl_url.text())
        if not urls:
            QMessageBox.information(
                self, "قائمة الانتظار",
                "الصق لينك أو كذا لينك في الشريط الأول.")
            return
        if not self.ensure_download_dirs():
            return
        preference = self._queue_preference()
        for url in urls:
            if downloader.is_playlist_url(url):
                self._fetch_playlist_into_queue(url, preference)
            else:
                self.download_queue.add(url, preference)
        self._refresh_queue_list()
        self._process_queue()

    def _import_youtube_playlist(self):
        url = downloader.extract_url(self.dl_url.text())
        if not url.startswith("http"):
            url, ok = QInputDialog.getText(
                self, "استيراد بلاي ليست يوتيوب",
                "لينك البلاي ليست:")
            if not ok or not url.strip().startswith("http"):
                return
            url = url.strip()
        if not self.ensure_download_dirs():
            return
        self._fetch_playlist_into_queue(url, self._queue_preference())

    def _fetch_playlist_into_queue(self, url, preference):
        self.dl_status.setText("بجيب عناصر البلاي ليست…")
        self._playlist_worker = PlaylistFetchWorker(url)
        self._playlist_worker.done.connect(
            lambda items: self._playlist_fetched(items, preference))
        self._playlist_worker.failed.connect(
            lambda msg: self.dl_status.setText(
                "⚠ جلب البلاي ليست فشل: " + msg))
        self._playlist_worker.start()

    def _playlist_fetched(self, items, preference):
        self.download_queue.add_many(items, preference)
        self.dl_status.setText(
            "اتضافت %d أغنية من البلاي ليست لقائمة الانتظار"
            % len(items))
        self._refresh_queue_list()
        self._process_queue()

    def _process_queue(self):
        if self._queue_worker and self._queue_worker.isRunning():
            return
        job = self.download_queue.next_waiting()
        if not job:
            self._refresh_queue_list()
            return
        if not self.ensure_download_dirs():
            return
        job["status"] = "downloading"
        self._refresh_queue_list()
        self.dl_progress.setValue(0)
        self.dl_progress.show()
        self._queue_worker = QueueDownloadWorker(
            job, self._download_settings(), self._ffmpeg_ready())
        self._queue_worker.progress.connect(self._download_progress)
        self._queue_worker.done.connect(self._queue_job_done)
        self._queue_worker.failed.connect(self._queue_job_failed)
        self._queue_worker.start()

    def _queue_job_done(self, job, path, info):
        job["status"] = "done"
        job["path"] = path
        choice = job.get("choice") or {}
        self.library.add_download({
            "url": job["url"],
            "title": info.get("title") or job["title"] or
            os.path.splitext(os.path.basename(path))[0],
            "channel": info.get("channel") or job["channel"],
            "kind": choice.get("kind", ""), "quality": choice.get("label", ""),
            "ext": choice.get("ext", ""),
            "size": os.path.getsize(path) if os.path.isfile(path) else 0,
            "path": path, "thumbnail": info.get("thumbnail", ""),
            "status": "done"})
        self._last_download_path = path
        self.dl_status.setText("✅ اتنزّل في: " + path)
        self.refresh_downloads()
        if os.path.splitext(path)[1].lower() in lib.AUDIO_EXTS:
            folder = os.path.dirname(path)
            if folder not in self.folders():
                self.folders_list.addItem(folder)
                self.library.set_setting("folders", self.folders())
                self._update_watcher()
            self.rescan()
        self._refresh_queue_list()
        self._process_queue()

    def _queue_job_failed(self, job, message):
        job["status"] = "failed"
        job["error"] = message
        self._refresh_queue_list()
        self._process_queue()

    def _clear_finished_queue(self):
        self.download_queue.clear_finished()
        self._refresh_queue_list()

    # ================= تحديث صغير =================
    def _check_selfupdate(self):
        self.selfupdate_label.setText("بفحص تحديث صغير من الريبو…")
        self._selfupdate_worker = SelfUpdateWorker("check")
        self._selfupdate_worker.checked.connect(self._selfupdate_checked)
        self._selfupdate_worker.failed.connect(
            lambda msg: self.selfupdate_label.setText("⚠ " + msg))
        self._selfupdate_worker.start()

    def _selfupdate_checked(self, update):
        if not update:
            self.selfupdate_label.setText(
                "✅ إنت على أحدث نسخة (%s)، مفيش تحديث صغير جديد."
                % VERSION)
            return
        self._pending_selfupdate = update
        size_kb = max(1, int((update.get("size") or 0) / 1024))
        answer = QMessageBox.question(
            self, "تحديث صغير",
            "فيه تحديث صغير %s (كود بس، حوالي %d كيلوبايت بدل "
            "EXE كامل).\n%s\n\nأنزّله دلوقتي ويتفعّل بعد إعادة "
            "التشغيل؟" % (update["version"], size_kb,
                          update.get("notes") or ""))
        if answer != QMessageBox.Yes:
            return
        self.selfupdate_label.setText("بنزّل التحديث الصغير…")
        self._selfupdate_worker = SelfUpdateWorker(
            "stage", update=update, download_root=self._dl_root or "")
        self._selfupdate_worker.staged.connect(self._selfupdate_staged)
        self._selfupdate_worker.failed.connect(
            lambda msg: self.selfupdate_label.setText("⚠ " + msg))
        self._selfupdate_worker.start()

    def _selfupdate_staged(self, version):
        answer = QMessageBox.question(
            self, "تحديث صغير",
            "التحديث %s جاهز. أعيد تشغيل البرنامج دلوقتي عشان "
            "يتفعّل؟ لو باظ، البرنامج هيرجع للنسخة الحالية لوحده."
            % version)
        if answer == QMessageBox.Yes:
            self._restart_app()
        else:
            self.selfupdate_label.setText(
                "✅ التحديث %s جاهز وهيتفعّل أول ما تقفل وتفتح."
                % version)

    def _restart_app(self):
        import subprocess
        import sys as _sys
        self._save_session()
        self._quitting = True
        if getattr(_sys, "frozen", False):
            subprocess.Popen([_sys.executable])
        else:
            subprocess.Popen([_sys.executable] + _sys.argv)
        QApplication.quit()

    # ================= نسخ احتياطي =================
    def _export_backup(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "نسخة احتياطية", "sona-backup.zip", "Zip (*.zip)")
        if path:
            backup_mod.export_backup(self.library, path)
            self.library.set_setting("last_backup_at",
                                     __import__("time").time())
            QMessageBox.information(self, "نسخ احتياطي",
                                    "اتحفظت النسخة في:\n" + path)

    def _import_backup(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "استعادة نسخة", "", "Zip (*.zip)")
        if not path:
            return
        try:
            summary = backup_mod.import_backup(self.library, path)
        except Exception as exc:
            QMessageBox.warning(self, "استعادة", "فشلت الاستعادة: %s" % exc)
            return
        self.refresh_sidebar()
        self.refresh_channels()
        self.refresh_downloads()
        QMessageBox.information(
            self, "استعادة",
            "رجعنا %(playlists)d بلاي ليست و%(favorites)d مفضلة "
            "و%(downloads)d تنزيل و%(channels)d قناة، من غير ما نمسح "
            "حاجة موجودة." % summary)

    # ================= أغنية: تحديد/تاجز/خصائص =================
    def _selected_tracks(self, table):
        rows = sorted({idx.row() for idx in table.selectedIndexes()})
        return [self.current_tracks[r] for r in rows
                if 0 <= r < len(self.current_tracks)]

    def _bulk_favorite(self, tracks):
        for track in tracks:
            self.library.set_favorite(track["path"], True)
        self._apply_search()
        self.statusBar().showMessage(
            "♥ اتضاف %d للمفضلة" % len(tracks), 3000)

    def _bulk_to_playlist(self, tracks):
        names = [p["name"] for p in self.library.playlists()]
        name, ok = QInputDialog.getItem(
            self, "ضيف لبلاي ليست", "اختار أو اكتب اسم جديد:",
            names, 0, True)
        if ok and name.strip():
            pid = self.library.create_playlist(name.strip())
            added = self.library.add_to_playlist(
                pid, [t["path"] for t in tracks])
            self.refresh_sidebar()
            self.statusBar().showMessage(
                "اتضاف %d أغنية ✅" % added, 3000)

    def _group_opened_value(self, field, value):
        tracks = self.library.tracks_where(field, value)
        if field == "album":
            tracks.sort(key=lambda t: (t.get("track_no") or 0,
                                       (t.get("title") or "").lower()))
            self.show_tracks(tracks, "💿 " + value, keep_order=True)
        else:
            self.show_tracks(tracks, value)

    def _group_menu(self, pos):
        item = self.group_list.itemAt(pos)
        if not item:
            return
        field, value = item.data(Qt.UserRole)
        tracks = self.library.tracks_where(field, value)
        menu = QMenu(self)
        menu.addAction("▶ شغّل الكل", lambda: self._play_tracks(tracks))
        menu.addAction("🔀 شغّل الكل مخلوط",
                       lambda: self._play_tracks(tracks, shuffle=True))
        menu.addAction("ضيف الكل لبلاي ليست…",
                       lambda: self._bulk_to_playlist(tracks))
        if field == "folder":
            menu.addAction("اعمل بلاي ليست من الفولدر ده", lambda: (
                self.library.playlist_from_folder(value),
                self.refresh_sidebar(),
                self.statusBar().showMessage("اتعملت البلاي ليست ✅", 3000)))
        menu.exec(self.group_list.viewport().mapToGlobal(pos))

    def _play_tracks(self, tracks, shuffle=False):
        if not tracks:
            return
        paths = [t["path"] for t in tracks]
        self.queue.set_queue(paths, 0)
        if shuffle:
            self.queue.set_shuffle(True)
            self.shuffle_btn.setChecked(True)
        self._load_track(self.queue.current(), autoplay=True)

    def _edit_tags(self, track):
        dialog = QDialog(self)
        dialog.setWindowTitle("✏ تعديل التاجز")
        form = QFormLayout(dialog)
        edits = {}
        for key, label in [("title", "العنوان"), ("artist", "الفنان"),
                           ("album", "الألبوم"), ("genre", "النوع"),
                           ("year", "السنة"), ("track_no", "رقم التراك")]:
            edit = QLineEdit(str(track.get(key) or ""))
            edits[key] = edit
            form.addRow(label, edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        fields = {key: edit.text().strip() for key, edit in edits.items()}
        try:
            updated = self.library.update_track_tags(track["path"], fields)
        except Exception as exc:
            QMessageBox.warning(self, "تعديل التاجز",
                                "معرفناش نكتب التاجز: %s" % exc)
            return
        track.update(updated)
        self._apply_search()
        self.statusBar().showMessage("اتحفظت التاجز في الملف ✅", 3000)

    def _properties(self, track):
        size = os.path.getsize(track["path"]) \
            if os.path.isfile(track["path"]) else 0
        QMessageBox.information(
            self, "خصائص الأغنية",
            "العنوان: %s\nالفنان: %s\nالألبوم: %s\nالنوع: %s\n"
            "السنة: %s\nالتراك: %s\nالمدة: %s\nالحجم: %.1f م.ب\n"
            "اتشغلت: %d مرة\nالمسار: %s" % (
                track.get("title"), track.get("artist"),
                track.get("album"), track.get("genre"),
                track.get("year") or "—", track.get("track_no") or "—",
                fmt_duration(track.get("duration")), size / 1048576.0,
                track.get("play_count") or 0, track["path"]))

    # ================= سرعة وإكولايزر =================
    def _speed_menu(self):
        menu = QMenu(self)
        for rate in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            menu.addAction("%sx" % rate,
                           lambda _=False, r=rate:
                           self.player.setPlaybackRate(r))
        menu.exec(self.mapToGlobal(self.rect().bottomRight()))

    def _equalizer_info(self):
        QMessageBox.information(
            self, "الإكولايزر",
            "بصراحة: QtMultimedia على ويندوز ما فيهوش إكولايزر جاهز، "
            "وعمل واحد حقيقي محتاج معالجة صوت لحظية بمكتبة تانية "
            "هتزوّد حجم البرنامج وتعقيده. فسبناه بره النسخة دي بدل "
            "ما نعمل أزرار شكل بس ما بتعملش حاجة. البديل العملي: "
            "إكولايزر الويندوز نفسه من إعدادات الصوت، أو إكولايزر "
            "السماعة/كارت الصوت.")

    # ================= تحديث المطور =================
    def check_updates(self, manual=False):
        if self._update_worker and self._update_worker.isRunning():
            return
        if manual:
            self.statusBar().showMessage("بفحص التحديثات…")
        self._update_worker = UpdateWorker(
            snoozed_upstream=self.library.get_setting(
                "snoozed_upstream", ""),
            snoozed_windows=self.library.get_setting("snoozed_windows", ""))
        self._update_worker.notice.connect(self._show_notice)
        if manual:
            self._update_worker.finished_check.connect(
                lambda found: self.statusBar().showMessage(
                    "فيه تحديث، شوف البانر فوق 🔔" if found
                    else "مفيش تحديثات جديدة، إحنا مواكبين ✅", 5000))
        self._update_worker.start()

    def _show_notice(self, notice):
        self._notice = notice
        if notice["kind"] == "upstream":
            text = ("🔔 المطور نزّل Sona %s — نسخة الويندوز دي مواكبة %s "
                    "ومحتاجة تحديث عشان تواكب الجديد."
                    % (notice["version"], notice["baseline"]))
        else:
            text = ("🔔 فيه نسخة ويندوز أحدث: %s (إنت على %s)."
                    % (notice["version"], notice["baseline"]))
        self.banner_label.setText(text)
        self.banner.show()

    def _open_notice(self):
        if self._notice and self._notice.get("url"):
            webbrowser.open(self._notice["url"])

    def _snooze_notice(self):
        if self._notice:
            key = "snoozed_upstream" if self._notice["kind"] == "upstream" \
                else "snoozed_windows"
            self.library.set_setting(key, self._notice["version"])
        self.banner.hide()
        self._notice = None
        self._fetch_worker = None
        self._download_worker = None
        self._ffmpeg_worker = None
        self._pending_after_ffmpeg = None
        self._channel_worker = None
        self._dl_info = None
        self._dl_options = []
        self._watcher = QFileSystemWatcher(self)
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.timeout.connect(self.rescan)
        self._watcher.directoryChanged.connect(
            lambda _p: self._watch_timer.start(2500))
