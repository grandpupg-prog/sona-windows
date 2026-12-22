"""مكتبة المزيكا: فحص فولدرات، قراءة تاجز بـmutagen، وحفظ في SQLite.

البيانات بتتحفظ في %APPDATA%\\SonaWindows على ويندوز، ومسار بديل
قابل للاختبار على أي نظام (متغير بيئة SONA_WINDOWS_DATA أو تمرير
data_dir صراحة).
"""
import hashlib
import shutil
import json
import os
import sqlite3
import threading
import time

AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus",
              ".wav", ".wma", ".aiff", ".aif"}

UNKNOWN_ARTIST = "فنان غير معروف"
UNKNOWN_ALBUM = "ألبوم غير معروف"
UNKNOWN_GENRE = "نوع غير معروف"


def default_data_dir():
    override = os.environ.get("SONA_WINDOWS_DATA")
    if override:
        return override
    appdata = os.environ.get("APPDATA")
    if appdata:
        return os.path.join(appdata, "SonaWindows")
    return os.path.join(os.path.expanduser("~"), ".local", "share",
                        "SonaWindows")


def _first(tags, keys):
    for key in keys:
        try:
            val = tags.get(key)
        except Exception:
            val = None
        if val is None:
            continue
        if isinstance(val, (list, tuple)):
            if not val:
                continue
            val = val[0]
        text = str(val).strip()
        if text:
            return text
    return ""


def _parse_track_no(text):
    try:
        return int(str(text).split("/")[0])
    except (ValueError, AttributeError):
        return 0


def _parse_year(text):
    digits = "".join(c for c in str(text or "") if c.isdigit())
    return int(digits[:4]) if len(digits) >= 4 else 0


def read_tags(path):
    """يقرأ تاجز ملف صوت. بيرجع dict أو يرمي استثناء لو الملف بايظ
    تماماً (الفحص بيعديه ويسجله)."""
    from mutagen import File as MutagenFile

    audio = MutagenFile(path)
    if audio is None:
        raise ValueError("مش ملف صوت معروف: %s" % path)
    tags = audio.tags
    duration = 0.0
    try:
        duration = float(audio.info.length)
    except Exception:
        pass

    title = artist = album = genre = year = track_no = ""
    if tags is not None:
        # ID3 (mp3/wav/aiff) وبعده Vorbis comment (flac/ogg/opus)
        # وبعده MP4 (m4a) وASF (wma) — بنجرّب الكل بالترتيب.
        title = _first(tags, ["TIT2", "title", "\xa9nam", "Title"])
        artist = _first(tags, ["TPE1", "artist", "\xa9ART", "aART",
                               "Author", "WM/AlbumArtist"])
        album = _first(tags, ["TALB", "album", "\xa9alb", "WM/AlbumTitle"])
        genre = _first(tags, ["TCON", "genre", "\xa9gen", "WM/Genre"])
        year = _first(tags, ["TDRC", "TYER", "date", "year", "\xa9day",
                             "WM/Year"])
        track_no = _first(tags, ["TRCK", "tracknumber", "WM/TrackNumber"])
        if not track_no:
            trkn = tags.get("trkn") if hasattr(tags, "get") else None
            if trkn:
                try:
                    track_no = str(trkn[0][0])
                except Exception:
                    pass
    if not title:
        title = os.path.splitext(os.path.basename(path))[0]
    return {
        "path": os.path.abspath(path),
        "title": title,
        "artist": artist or UNKNOWN_ARTIST,
        "album": album or UNKNOWN_ALBUM,
        "genre": genre or UNKNOWN_GENRE,
        "year": _parse_year(year),
        "track_no": _parse_track_no(track_no),
        "duration": duration,
        "folder": os.path.dirname(os.path.abspath(path)),
    }


def extract_cover(path):
    """صورة الغلاف المدمجة كبايتات، أو None."""
    try:
        from mutagen import File as MutagenFile
        audio = MutagenFile(path)
        if audio is None or audio.tags is None:
            return None
        tags = audio.tags
        for key in list(tags.keys()):
            if str(key).startswith("APIC"):
                data = tags[key].data
                if data:
                    return bytes(data)
        covr = tags.get("covr") if hasattr(tags, "get") else None
        if covr:
            return bytes(covr[0])
        pics = getattr(audio, "pictures", None)
        if pics:
            return bytes(pics[0].data)
        # FLAC/OGG: metadata block picture
        for key in ("metadata_block_picture",):
            vals = tags.get(key) if hasattr(tags, "get") else None
            if vals:
                import base64
                from mutagen.flac import Picture
                pic = Picture(base64.b64decode(vals[0]))
                return bytes(pic.data)
    except Exception:
        return None
    return None


def dominant_color(image_bytes, fallback=(24, 119, 242)):
    """لون غالب مشبّع من صورة الغلاف عشان تلوين الواجهة."""
    if not image_bytes:
        return fallback
    try:
        import io
        from PIL import Image
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img.thumbnail((64, 64))
        pixels = list(img.getdata())
        # نفضّل البكسلات المشبعة والمش غامقة أوي ولا فاتحة أوي
        best, best_score = None, -1
        buckets = {}
        for r, g, b in pixels:
            key = (r // 32, g // 32, b // 32)
            buckets.setdefault(key, []).append((r, g, b))
        for group in buckets.values():
            r = sum(p[0] for p in group) // len(group)
            g = sum(p[1] for p in group) // len(group)
            b = sum(p[2] for p in group) // len(group)
            mx, mn = max(r, g, b), min(r, g, b)
            saturation = (mx - mn) / mx if mx else 0
            brightness = mx / 255.0
            score = len(group) * (0.3 + saturation) * \
                (1.0 - abs(brightness - 0.55))
            if score > best_score:
                best, best_score = (r, g, b), score
        return best or fallback
    except Exception:
        return fallback



def write_tags(path, fields):
    """يكتب title/artist/album/genre/year/track_no في ملف الصوت
    حسب صيغته (ID3 أو Vorbis أو MP4 أو ASF). الحقول الفاضية بتتمسح."""
    from mutagen import File as MutagenFile
    audio = MutagenFile(path)
    if audio is None:
        raise ValueError("مش ملف صوت معروف: %s" % path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    module = type(tags).__module__

    def put(key, value):
        if value in (None, ""):
            try:
                del tags[key]
            except Exception:
                pass
        else:
            tags[key] = value

    title = fields.get("title", "")
    artist = fields.get("artist", "")
    album = fields.get("album", "")
    genre = fields.get("genre", "")
    year = str(fields.get("year") or "")
    track_no = str(fields.get("track_no") or "")

    if "id3" in module or "wave" in module or "aiff" in module:
        from mutagen.id3 import TALB, TCON, TDRC, TIT2, TPE1, TRCK
        frames = {"TIT2": TIT2(encoding=3, text=title),
                  "TPE1": TPE1(encoding=3, text=artist),
                  "TALB": TALB(encoding=3, text=album),
                  "TCON": TCON(encoding=3, text=genre),
                  "TDRC": TDRC(encoding=3, text=year),
                  "TRCK": TRCK(encoding=3, text=track_no)}
        values = {"TIT2": title, "TPE1": artist, "TALB": album,
                  "TCON": genre, "TDRC": year, "TRCK": track_no}
        for key, frame in frames.items():
            put(key, frame if values[key] else "")
    elif "mp4" in module:
        put("\xa9nam", [title] if title else "")
        put("\xa9ART", [artist] if artist else "")
        put("\xa9alb", [album] if album else "")
        put("\xa9gen", [genre] if genre else "")
        put("\xa9day", [year] if year else "")
        put("trkn", [(int(track_no), 0)] if track_no.isdigit() else "")
    elif "asf" in module:
        put("Title", title)
        put("Author", artist)
        put("WM/AlbumTitle", album)
        put("WM/Genre", genre)
        put("WM/Year", year)
        put("WM/TrackNumber", track_no)
    else:  # Vorbis comment: flac/ogg/opus
        put("title", [title] if title else "")
        put("artist", [artist] if artist else "")
        put("album", [album] if album else "")
        put("genre", [genre] if genre else "")
        put("date", [year] if year else "")
        put("tracknumber", [track_no] if track_no else "")
    audio.save()


class Library:
    """قاعدة بيانات المكتبة والبلاي ليست والإعدادات (SQLite)."""

    def __init__(self, data_dir=None):
        self.data_dir = data_dir or default_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.db_path = os.path.join(self.data_dir, "library.db")
        self._lock = threading.RLock()
        # الفحص بيشتغل في خيط خلفي، فالاتصال لازم يقبل خيوط تانية
        self.conn = sqlite3.connect(self.db_path,
                                    check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        c = self.conn
        c.executescript("""
        CREATE TABLE IF NOT EXISTS tracks(
            path TEXT PRIMARY KEY, title TEXT, artist TEXT, album TEXT,
            genre TEXT, year INTEGER, track_no INTEGER, duration REAL,
            folder TEXT, mtime REAL, size INTEGER,
            play_count INTEGER DEFAULT 0, last_played REAL DEFAULT 0,
            favorite INTEGER DEFAULT 0, added_at REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS playlists(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS playlist_items(
            playlist_id INTEGER, path TEXT, position INTEGER,
            PRIMARY KEY(playlist_id, path));
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS downloads(
            id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT, title TEXT,
            channel TEXT, kind TEXT, quality TEXT, ext TEXT, size INTEGER,
            path TEXT, thumbnail TEXT, status TEXT, created_at REAL);
        CREATE TABLE IF NOT EXISTS play_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT,
            played_at REAL);
        CREATE TABLE IF NOT EXISTS followed_channels(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, url TEXT UNIQUE,
            last_video_id TEXT DEFAULT '', added_at REAL);
        """)
        c.commit()

    def close(self):
        self.conn.close()

    # ---------- إعدادات ----------
    def get_setting(self, key, default=None):
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (ValueError, TypeError):
            return row["value"]

    def set_setting(self, key, value):
        self.conn.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)))
        self.conn.commit()

    # ---------- فحص ----------
    def scan_folders(self, folders, progress=None, excluded=None):
        with self._lock:
            return self._scan_folders(folders, progress, excluded)

    def _scan_folders(self, folders, progress=None, excluded=None):
        """يفحص الفولدرات recursively، يحدّث المكتبة، يشيل المحذوف.
        بيرجع dict فيه added/updated/removed/errors (قائمة مسارات بايظة)."""
        seen = set()
        errors = []
        added = updated = 0
        files = []
        excluded_abs = [os.path.abspath(e) for e in (excluded or [])]
        def _excluded(path):
            apath = os.path.abspath(path)
            return any(apath == e or apath.startswith(e + os.sep)
                       for e in excluded_abs)
        for folder in folders:
            if _excluded(folder):
                continue
            for root, dirs, names in os.walk(folder):
                dirs[:] = [d for d in dirs
                           if not _excluded(os.path.join(root, d))]
                for name in names:
                    if os.path.splitext(name)[1].lower() in AUDIO_EXTS:
                        files.append(os.path.join(root, name))
        existing = {r["path"]: r for r in
                    self.conn.execute("SELECT * FROM tracks")}
        for i, path in enumerate(files):
            apath = os.path.abspath(path)
            seen.add(apath)
            if progress:
                progress(i + 1, len(files), apath)
            try:
                st = os.stat(apath)
            except OSError:
                errors.append(apath)
                continue
            old = existing.get(apath)
            if old and old["mtime"] == st.st_mtime and old["size"] == st.st_size:
                continue
            try:
                info = read_tags(apath)
            except Exception:
                errors.append(apath)
                continue
            self.conn.execute(
                "INSERT INTO tracks(path,title,artist,album,genre,year,"
                "track_no,duration,folder,mtime,size,added_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(path) DO UPDATE SET title=excluded.title,"
                "artist=excluded.artist,album=excluded.album,"
                "genre=excluded.genre,year=excluded.year,"
                "track_no=excluded.track_no,duration=excluded.duration,"
                "folder=excluded.folder,"
                "mtime=excluded.mtime,size=excluded.size",
                (info["path"], info["title"], info["artist"], info["album"],
                 info["genre"], info["year"], info["track_no"],
                 info["duration"], info["folder"],
                 st.st_mtime, st.st_size,
                 old["added_at"] if old else time.time()))
            if old:
                updated += 1
            else:
                added += 1
        removed = 0
        for path in list(existing):
            # نشيل بس اللي كان جوه فولدرات الفحص الحالية واختفى،
            # عشان فحص فولدر واحد ما يمسحش مكتبة فولدرات تانية.
            if path not in seen and (any(
                    path.startswith(os.path.abspath(f) + os.sep)
                    for f in folders) or _excluded(path)):
                self.conn.execute("DELETE FROM tracks WHERE path=?", (path,))
                self.conn.execute(
                    "DELETE FROM playlist_items WHERE path=?", (path,))
                removed += 1
        self.conn.commit()
        return {"added": added, "updated": updated, "removed": removed,
                "errors": errors, "total": len(files)}

    # ---------- استعلامات ----------
    @staticmethod
    def _clean(row):
        d = dict(row)
        d.pop("lyrics", None)  # عمود قديم من نسخ سابقة، الميزة اتشالت
        return d

    def all_tracks(self):
        return [self._clean(r) for r in
                self.conn.execute("SELECT * FROM tracks")]

    def track(self, path):
        row = self.conn.execute(
            "SELECT * FROM tracks WHERE path=?", (path,)).fetchone()
        return self._clean(row) if row else None

    def groups(self, field):
        """[(name, count)] لحقل artist/album/genre/folder."""
        assert field in ("artist", "album", "genre", "folder")
        rows = self.conn.execute(
            "SELECT %s AS name, COUNT(*) AS n FROM tracks "
            "GROUP BY %s ORDER BY name" % (field, field))
        return [(r["name"], r["n"]) for r in rows]

    def tracks_where(self, field, value):
        assert field in ("artist", "album", "genre", "folder")
        rows = self.conn.execute(
            "SELECT * FROM tracks WHERE %s=?" % field, (value,))
        return [self._clean(r) for r in rows]

    def favorites(self):
        return [self._clean(r) for r in self.conn.execute(
            "SELECT * FROM tracks WHERE favorite=1 ORDER BY title")]

    def recent(self, limit=100):
        return [self._clean(r) for r in self.conn.execute(
            "SELECT * FROM tracks WHERE last_played>0 "
            "ORDER BY last_played DESC LIMIT ?", (limit,))]

    def top_played(self, limit=100):
        return [self._clean(r) for r in self.conn.execute(
            "SELECT * FROM tracks WHERE play_count>0 "
            "ORDER BY play_count DESC, last_played DESC LIMIT ?", (limit,))]

    def set_favorite(self, path, fav):
        self.conn.execute("UPDATE tracks SET favorite=? WHERE path=?",
                          (1 if fav else 0, path))
        self.conn.commit()

    def record_play(self, path, when=None):
        when = time.time() if when is None else when
        self.conn.execute(
            "UPDATE tracks SET play_count=play_count+1, last_played=? "
            "WHERE path=?", (when, path))
        self.conn.execute(
            "INSERT INTO play_events(path, played_at) VALUES(?,?)",
            (path, when))
        self.conn.commit()


    # ---------- بلاي ليست ذكية / مكررات / إحصائيات ----------
    def smart_playlist_tracks(self, rules, now=None):
        """بلاي ليست بقواعد: artist/genre (نص جزئي)، year_from/year_to،
        not_played_days (ما اتسمعتش من مدة أو أبداً)، min_plays
        (الأكثر تشغيلاً)، favorites_only، limit، sort
        (plays/recent/title)."""
        rules = rules or {}
        now = time.time() if now is None else now
        tracks = self.all_tracks()
        def keep(t):
            if rules.get("artist") and rules["artist"].lower() not in \
                    (t.get("artist") or "").lower():
                return False
            if rules.get("genre") and rules["genre"].lower() not in \
                    (t.get("genre") or "").lower():
                return False
            if rules.get("year_from") and \
                    (t.get("year") or 0) < int(rules["year_from"]):
                return False
            if rules.get("year_to") and \
                    (t.get("year") or 9999) > int(rules["year_to"]):
                return False
            if rules.get("favorites_only") and not t.get("favorite"):
                return False
            if rules.get("min_plays") and \
                    (t.get("play_count") or 0) < int(rules["min_plays"]):
                return False
            days = rules.get("not_played_days")
            if days:
                last = t.get("last_played") or 0
                if last and now - last < int(days) * 86400:
                    return False
            return True
        tracks = [t for t in tracks if keep(t)]
        sort = rules.get("sort") or "plays"
        if sort == "recent":
            tracks.sort(key=lambda t: -(t.get("last_played") or 0))
        elif sort == "title":
            tracks.sort(key=lambda t: (t.get("title") or "").lower())
        else:
            tracks.sort(key=lambda t: (-(t.get("play_count") or 0),
                                       (t.get("title") or "").lower()))
        limit = int(rules.get("limit") or 0)
        return tracks[:limit] if limit else tracks

    def create_smart_playlist(self, name, rules):
        """ينشئ/يحدّث بلاي ليست من قواعد ويحفظ القواعد عشان تتحدّث."""
        pid = self.create_playlist(name)
        tracks = self.smart_playlist_tracks(rules)
        self.conn.execute(
            "DELETE FROM playlist_items WHERE playlist_id=?", (pid,))
        self.conn.commit()
        self.add_to_playlist(pid, [t["path"] for t in tracks])
        all_rules = self.get_setting("smart_playlist_rules", {}) or {}
        all_rules[str(pid)] = rules or {}
        self.set_setting("smart_playlist_rules", all_rules)
        return pid, len(tracks)

    def refresh_smart_playlist(self, playlist_id):
        rules = (self.get_setting("smart_playlist_rules", {}) or {}).get(
            str(playlist_id))
        if rules is None:
            return None
        tracks = self.smart_playlist_tracks(rules)
        self.conn.execute(
            "DELETE FROM playlist_items WHERE playlist_id=?",
            (playlist_id,))
        self.conn.commit()
        self.add_to_playlist(playlist_id, [t["path"] for t in tracks])
        return len(tracks)

    def find_duplicates(self):
        """مجموعات أغاني مكررة: نفس العنوان والفنان والمدة تقريباً،
        أو نفس الحجم والمدة بالظبط. كل مجموعة مرتبة: الأحسن يفضل
        (الأكبر حجماً = جودة أعلى غالباً، والمفضلة الأول)."""
        groups = {}
        for t in self.all_tracks():
            title = (t.get("title") or "").strip().lower()
            artist = (t.get("artist") or "").strip().lower()
            duration = round(t.get("duration") or 0)
            if title and artist:
                key = ("meta", title, artist, duration)
            elif t.get("size"):
                key = ("size", t["size"], duration)
            else:
                continue
            groups.setdefault(key, []).append(t)
        result = []
        for key, tracks in groups.items():
            if len(tracks) < 2:
                continue
            tracks.sort(key=lambda t: (-(t.get("favorite") or 0),
                                       -(t.get("size") or 0),
                                       t["path"]))
            result.append({"key": key, "keep": tracks[0],
                           "extras": tracks[1:]})
        result.sort(key=lambda g: (g["keep"].get("title") or "").lower())
        return result

    def move_duplicates(self, extras, dest_root):
        """ينقل الزيادة لفولدر مكررات (مش حذف نهائي) ويشيلها من
        المكتبة والبلاي ليست. يرجع قائمة (من, إلى)."""
        os.makedirs(dest_root, exist_ok=True)
        moved = []
        for track in extras:
            src = track["path"] if isinstance(track, dict) else track
            if not os.path.isfile(src):
                continue
            dest = os.path.join(dest_root, os.path.basename(src))
            stem, ext = os.path.splitext(dest)
            counter = 1
            while os.path.exists(dest):
                counter += 1
                dest = "%s (%d)%s" % (stem, counter, ext)
            shutil.move(src, dest)
            self.conn.execute("DELETE FROM tracks WHERE path=?", (src,))
            self.conn.execute(
                "DELETE FROM playlist_items WHERE path=?", (src,))
            moved.append((src, dest))
        self.conn.commit()
        return moved

    def listening_stats(self, now=None):
        """إحصائيات سماع: أكتر فنان/أغنية، عدد مرات التشغيل، وقت
        سماع تقديري (مدة × مرات)، وتشغيلات آخر 7 أيام."""
        now = time.time() if now is None else now
        tracks = self.all_tracks()
        played = [t for t in tracks if t.get("play_count")]
        total_plays = sum(t["play_count"] for t in played)
        est_seconds = sum((t.get("duration") or 0) * t["play_count"]
                          for t in played)
        by_artist = {}
        for t in played:
            artist = t.get("artist") or "مش معروف"
            by_artist[artist] = by_artist.get(artist, 0) + t["play_count"]
        top_artist = max(by_artist.items(), key=lambda kv: kv[1],
                         default=("", 0))
        top_track = max(played, key=lambda t: t["play_count"],
                        default=None)
        per_day = []
        for back in range(6, -1, -1):
            day_start = now - back * 86400
            day = time.strftime("%Y-%m-%d", time.localtime(day_start))
            count = self.conn.execute(
                "SELECT COUNT(*) AS n FROM play_events "
                "WHERE date(played_at,'unixepoch','localtime')=?",
                (day,)).fetchone()["n"]
            per_day.append({"day": day, "plays": count})
        return {
            "total_tracks": len(tracks),
            "total_plays": total_plays,
            "estimated_seconds": est_seconds,
            "top_artist": top_artist[0], "top_artist_plays": top_artist[1],
            "top_track": (top_track or {}).get("title") or "",
            "top_track_plays": (top_track or {}).get("play_count") or 0,
            "favorites": sum(1 for t in tracks if t.get("favorite")),
            "per_day": per_day,
        }

    # ---------- بلاي ليست ----------
    def playlists(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT p.id, p.name, COUNT(i.path) AS n FROM playlists p "
            "LEFT JOIN playlist_items i ON i.playlist_id=p.id "
            "GROUP BY p.id ORDER BY p.name")]

    def create_playlist(self, name):
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO playlists(name) VALUES(?)", (name,))
        self.conn.commit()
        row = self.conn.execute(
            "SELECT id FROM playlists WHERE name=?", (name,)).fetchone()
        return row["id"] if row else cur.lastrowid

    def rename_playlist(self, playlist_id, name):
        self.conn.execute("UPDATE playlists SET name=? WHERE id=?",
                          (name, playlist_id))
        self.conn.commit()

    def delete_playlist(self, playlist_id):
        self.conn.execute("DELETE FROM playlist_items WHERE playlist_id=?",
                          (playlist_id,))
        self.conn.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))
        self.conn.commit()

    def playlist_tracks(self, playlist_id):
        rows = self.conn.execute(
            "SELECT t.* FROM playlist_items i JOIN tracks t ON t.path=i.path "
            "WHERE i.playlist_id=? ORDER BY i.position", (playlist_id,))
        return [self._clean(r) for r in rows]

    def playlist_paths(self, playlist_id):
        return [t["path"] for t in self.playlist_tracks(playlist_id)]

    def add_to_playlist(self, playlist_id, paths):
        row = self.conn.execute(
            "SELECT COALESCE(MAX(position),-1) AS m FROM playlist_items "
            "WHERE playlist_id=?", (playlist_id,)).fetchone()
        pos = row["m"] + 1
        added = 0
        for path in paths:
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO playlist_items(playlist_id,path,"
                "position) VALUES(?,?,?)", (playlist_id, path, pos))
            if cur.rowcount:
                pos += 1
                added += 1
        self.conn.commit()
        return added

    def remove_from_playlist(self, playlist_id, path):
        self.conn.execute(
            "DELETE FROM playlist_items WHERE playlist_id=? AND path=?",
            (playlist_id, path))
        self.conn.commit()
        self._renumber(playlist_id)

    def move_in_playlist(self, playlist_id, path, delta):
        paths = self.playlist_paths(playlist_id)
        if path not in paths:
            return False
        i = paths.index(path)
        j = i + delta
        if not (0 <= j < len(paths)):
            return False
        paths[i], paths[j] = paths[j], paths[i]
        for pos, p in enumerate(paths):
            self.conn.execute(
                "UPDATE playlist_items SET position=? "
                "WHERE playlist_id=? AND path=?", (pos, playlist_id, p))
        self.conn.commit()
        return True

    def _renumber(self, playlist_id):
        for pos, p in enumerate(self.playlist_paths(playlist_id)):
            self.conn.execute(
                "UPDATE playlist_items SET position=? "
                "WHERE playlist_id=? AND path=?", (pos, playlist_id, p))
        self.conn.commit()

    # ---------- تنزيلات وقنوات متابَعة ----------
    def add_download(self, record):
        cur = self.conn.execute(
            "INSERT INTO downloads(url,title,channel,kind,quality,ext,"
            "size,path,thumbnail,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (record.get("url", ""), record.get("title", ""),
             record.get("channel", ""), record.get("kind", ""),
             record.get("quality", ""), record.get("ext", ""),
             int(record.get("size") or 0), record.get("path", ""),
             record.get("thumbnail", ""), record.get("status", "done"),
             record.get("created_at") or time.time()))
        self.conn.commit()
        return cur.lastrowid

    def downloads(self, limit=200):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM downloads ORDER BY created_at DESC LIMIT ?",
            (limit,))]

    def delete_download(self, download_id):
        self.conn.execute("DELETE FROM downloads WHERE id=?", (download_id,))
        self.conn.commit()

    def clear_downloads(self):
        self.conn.execute("DELETE FROM downloads")
        self.conn.commit()

    def followed_channels(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM followed_channels ORDER BY added_at")]

    def add_channel(self, name, url):
        self.conn.execute(
            "INSERT OR IGNORE INTO followed_channels(name,url,added_at) "
            "VALUES(?,?,?)", (name or url, url, time.time()))
        self.conn.commit()

    def delete_channel(self, channel_id):
        self.conn.execute("DELETE FROM followed_channels WHERE id=?",
                          (channel_id,))
        self.conn.commit()

    def set_channel_last_video(self, channel_id, video_id):
        self.conn.execute(
            "UPDATE followed_channels SET last_video_id=? WHERE id=?",
            (video_id, channel_id))
        self.conn.commit()

    # ---------- تعديل تاجز ----------
    def update_track_tags(self, path, fields):
        """يكتب التاجز في الملف نفسه ويحدّث صف المكتبة."""
        write_tags(path, fields)
        info = read_tags(path)
        self.conn.execute(
            "UPDATE tracks SET title=?,artist=?,album=?,genre=?,year=?,"
            "track_no=? WHERE path=?",
            (info["title"], info["artist"], info["album"], info["genre"],
             info["year"], info["track_no"], path))
        self.conn.commit()
        return self.track(path)

    def playlist_from_folder(self, folder, name=None):
        tracks = self.tracks_where("folder", os.path.abspath(folder))
        pid = self.create_playlist(
            name or os.path.basename(os.path.abspath(folder)) or folder)
        self.add_to_playlist(pid, [t["path"] for t in tracks])
        return pid


def cover_cache_path(data_dir, track_path):
    digest = hashlib.sha1(track_path.encode("utf-8")).hexdigest()
    return os.path.join(data_dir, "covers", digest + ".img")


def cached_cover(data_dir, track_path):
    """صورة الغلاف من الكاش أو استخراجها وحفظها. بيرجع بايتات أو None."""
    cache = cover_cache_path(data_dir, track_path)
    if os.path.isfile(cache):
        try:
            with open(cache, "rb") as f:
                data = f.read()
            return data or None
        except OSError:
            pass
    data = extract_cover(track_path)
    try:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "wb") as f:
            f.write(data or b"")
    except OSError:
        pass
    return data
