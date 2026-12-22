"""واجهة Sona Windows: عربي RTL، غامقة، ألوانها من صورة الألبوم."""
import os
import webbrowser

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence, QPixmap, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton,
    QSlider, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from . import APP_NAME, UPSTREAM_BASELINE, UPSTREAM_REPO, VERSION
from . import library as lib
from . import lyrics as lyr
from . import m3u, updater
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

    def __init__(self, library, folders):
        super().__init__()
        self.library = library
        self.folders = folders

    def run(self):
        result = self.library.scan_folders(
            self.folders,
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
        self.lyrics_lines = []
        self.lyrics_synced = False
        self._lyric_index = -2
        self._pending_seek = None
        self._sleep_timer = QTimer(self)
        self._sleep_timer.setSingleShot(True)
        self._sleep_timer.timeout.connect(self._sleep_stop)
        self._scan_worker = None
        self._update_worker = None
        self._notice = None

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.mediaStatusChanged.connect(self._on_media_status)
        self.player.playbackStateChanged.connect(self._on_state)

        self._build_ui()
        self._apply_style()
        self._restore_settings()
        self.refresh_sidebar()
        self.show_tracks(self.library.all_tracks(), "كل الأغاني")
        self._restore_session()
        if self.library.get_setting("auto_update_check", True):
            QTimer.singleShot(1200, lambda: self.check_updates(manual=False))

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
                ("شيل من البلاي ليست", self._remove_playlist_item)]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch(1)
        pl.addLayout(btns)
        self.playlist_table = self._make_track_table()
        pl.addWidget(self.playlist_table)
        self.pages.addWidget(playlist_page)

        self.pages.addWidget(self._make_settings_page())
        self.pages.addWidget(self._make_now_page())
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
        layout.addWidget(QLabel("فولدرات المزيكا"))
        self.folders_list = QListWidget()
        layout.addWidget(self.folders_list)
        row = QHBoxLayout()
        for label, slot in [("ضيف فولدر", self._add_folder),
                            ("شيل الفولدر المحدد", self._remove_folder),
                            ("افحص من جديد", self.rescan)]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        layout.addLayout(row)
        self.auto_check = QCheckBox(
            "افحص تحديثات مطور Sona الأصلي تلقائياً عند الفتح")
        self.auto_check.toggled.connect(
            lambda on: self.library.set_setting("auto_update_check", on))
        layout.addWidget(self.auto_check)
        manual = QPushButton("افحص التحديثات دلوقتي")
        manual.clicked.connect(lambda: self.check_updates(manual=True))
        layout.addWidget(manual)
        about = QLabel(
            "<b>%s</b> إصدار %s<br><br>"
            "نسخة ويندوز <b>غير رسمية</b> مستوحاة من مشروع Sona للأندرويد، "
            "مكتوبة من الصفر للويندوز.<br>"
            "المشروع الأصلي: <a href='https://github.com/%s'>github.com/%s</a><br>"
            "إصدار Sona الأصلي اللي النسخة دي مواكباه: %s<br>"
            "الرخصة: GPL-3.0 — المصدر متاح بنفس الرخصة.<br>"
            "مزيكتك وبياناتك على جهازك، والنت بيستخدم بس لفحص التحديثات."
            % (APP_NAME, VERSION, UPSTREAM_REPO, UPSTREAM_REPO,
               UPSTREAM_BASELINE))
        about.setWordWrap(True)
        about.setOpenExternalLinks(True)
        layout.addWidget(about)
        layout.addStretch(1)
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
        self.now_title = QLabel("")
        self.now_title.setObjectName("viewTitle")
        self.now_title.setWordWrap(True)
        left.addWidget(self.now_title)
        self.now_artist = QLabel("")
        left.addWidget(self.now_artist)
        left.addStretch(1)
        layout.addLayout(left, 1)
        mid = QVBoxLayout()
        mid.addWidget(QLabel("الكلمات"))
        self.lyrics_list = QListWidget()
        self.lyrics_list.setObjectName("lyrics")
        mid.addWidget(self.lyrics_list)
        layout.addLayout(mid, 1)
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
        expand = QPushButton("⤢ المشغل")
        expand.clicked.connect(lambda: self.pages.setCurrentIndex(4))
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
        r, g, b = self.accent
        accent = "rgb(%d,%d,%d)" % (r, g, b)
        self.setStyleSheet("""
        QMainWindow, QWidget { background:#121216; color:#f2f2f5;
            font-size:14px; }
        #sidebar { background:#1a1a20; border:none; padding:8px; }
        #sidebar::item { padding:9px 10px; border-radius:8px; }
        #sidebar::item:selected { background:%(a)s; color:white; }
        #viewTitle { font-size:22px; font-weight:bold; }
        #miniTitle { font-size:15px; font-weight:bold; }
        #playerBar { background:#1c1c22; border-top:2px solid %(a)s; }
        #banner { background:%(a)s; }
        #banner QLabel { color:white; font-weight:bold; }
        #bigCover { background:#1e1e26; border-radius:16px; font-size:90px; }
        QTableWidget { background:#16161c; gridline-color:#26262f;
            border:none; }
        QTableWidget::item { padding:6px; }
        QTableWidget::item:selected { background:%(a)s; color:white; }
        QHeaderView::section { background:#1e1e26; color:#cfcfd8;
            border:none; padding:7px; }
        QListWidget { background:#16161c; border:none; }
        QListWidget::item { padding:7px; }
        QListWidget::item:selected { background:%(a)s; color:white; }
        #lyrics::item { color:#9a9aa8; font-size:16px; }
        #lyrics::item:selected { background:transparent; color:%(a)s;
            font-weight:bold; font-size:19px; }
        QPushButton { background:#26262f; border:none; border-radius:9px;
            padding:7px 13px; }
        QPushButton:hover { background:%(a)s; color:white; }
        QPushButton:checked { background:%(a)s; color:white; }
        #playBtn { background:%(a)s; color:white; font-size:20px;
            border-radius:22px; padding:8px 18px; }
        QLineEdit, QComboBox { background:#1e1e26; border:1px solid #33333f;
            border-radius:9px; padding:7px 10px; }
        QSlider::groove:horizontal { height:5px; background:#33333f;
            border-radius:2px; }
        QSlider::handle:horizontal { width:14px; margin:-5px 0;
            border-radius:7px; background:%(a)s; }
        QSlider::sub-page:horizontal { background:%(a)s; border-radius:2px; }
        QStatusBar { background:#1a1a20; color:#9a9aa8; }
        """ % {"a": accent})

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
        super().closeEvent(event)

    # ================= السايدبار والعروض =================
    def refresh_sidebar(self):
        current = self.sidebar.currentItem()
        current_data = current.data(Qt.UserRole) if current else None
        self.sidebar.blockSignals(True)
        self.sidebar.clear()
        entries = [
            ("🎵 كل الأغاني", ("tracks", None)),
            ("🎤 الفنانين", ("group", "artist")),
            ("💿 الألبومات", ("group", "album")),
            ("🏷 الأنواع", ("group", "genre")),
            ("📁 الفولدرات", ("group", "folder")),
            ("♥ المفضلة", ("smart", "favorites")),
            ("🕘 الأخيرة", ("smart", "recent")),
            ("🔥 الأكثر تشغيلاً", ("smart", "top")),
        ]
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
        elif kind == "settings":
            self.view_title.setText("⚙ الإعدادات")
            self.pages.setCurrentIndex(3)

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
        self._scan_worker = ScanWorker(self.library, folders)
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
        lines, synced = lyr.load_lyrics(path, track.get("lyrics") or "")
        self.lyrics_lines = lines
        self.lyrics_synced = synced
        self._lyric_index = -2
        self.lyrics_list.clear()
        if lines:
            for entry in lines:
                self.lyrics_list.addItem(entry[1] if synced else entry)
        else:
            self.lyrics_list.addItem("مفيش كلمات للأغنية دي")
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
        self.play_btn.setText(
            "⏸" if state == QMediaPlayer.PlayingState else "▶")

    def _on_position(self, position):
        if not self.seek.isSliderDown():
            self.seek.setValue(position)
        self.time_label.setText(fmt_duration(position / 1000))
        if self.lyrics_synced and self.lyrics_lines:
            idx = lyr.current_line_index(self.lyrics_lines, position)
            if idx != self._lyric_index:
                self._lyric_index = idx
                if idx >= 0:
                    self.lyrics_list.setCurrentRow(idx)
                    self.lyrics_list.scrollToItem(
                        self.lyrics_list.item(idx),
                        QAbstractItemView.PositionAtCenter)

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
