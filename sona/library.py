"""مكتبة المزيكا: فحص فولدرات، قراءة تاجز بـmutagen، وحفظ في SQLite.

البيانات بتتحفظ في %APPDATA%\\SonaWindows على ويندوز، ومسار بديل
قابل للاختبار على أي نظام (متغير بيئة SONA_WINDOWS_DATA أو تمرير
data_dir صراحة).
"""
import hashlib
import json
import os
import sqlite3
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

    title = artist = album = genre = year = track_no = lyrics = ""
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
        lyrics = _first(tags, ["lyrics", "LYRICS", "\xa9lyr",
                               "WM/Lyrics"])
        if not lyrics:
            for key in list(tags.keys()):
                if str(key).startswith("USLT"):
                    lyrics = str(tags[key]).strip()
                    break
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
        "lyrics": lyrics,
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
    """يكتب title/artist/album/genre/year/track_no/lyrics في ملف الصوت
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
    lyrics = fields.get("lyrics", "")

    if "id3" in module or "wave" in module or "aiff" in module:
        from mutagen.id3 import (TALB, TCON, TDRC, TIT2, TPE1, TRCK,
                                 USLT)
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
        for key in list(tags.keys()):
            if str(key).startswith("USLT"):
                del tags[key]
        if lyrics:
            tags["USLT::ara"] = USLT(encoding=3, lang="ara", desc="",
                                      text=lyrics)
    elif "mp4" in module:
        put("\xa9nam", [title] if title else "")
        put("\xa9ART", [artist] if artist else "")
        put("\xa9alb", [album] if album else "")
        put("\xa9gen", [genre] if genre else "")
        put("\xa9day", [year] if year else "")
        put("trkn", [(int(track_no), 0)] if track_no.isdigit() else "")
        put("\xa9lyr", [lyrics] if lyrics else "")
    elif "asf" in module:
        put("Title", title)
        put("Author", artist)
        put("WM/AlbumTitle", album)
        put("WM/Genre", genre)
        put("WM/Year", year)
        put("WM/TrackNumber", track_no)
        put("WM/Lyrics", lyrics)
    else:  # Vorbis comment: flac/ogg/opus
        put("title", [title] if title else "")
        put("artist", [artist] if artist else "")
        put("album", [album] if album else "")
        put("genre", [genre] if genre else "")
        put("date", [year] if year else "")
        put("tracknumber", [track_no] if track_no else "")
        put("lyrics", [lyrics] if lyrics else "")
    audio.save()


class Library:
    """قاعدة بيانات المكتبة والبلاي ليست والإعدادات (SQLite)."""

    def __init__(self, data_dir=None):
        self.data_dir = data_dir or default_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.db_path = os.path.join(self.data_dir, "library.db")
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        c = self.conn
        c.executescript("""
        CREATE TABLE IF NOT EXISTS tracks(
            path TEXT PRIMARY KEY, title TEXT, artist TEXT, album TEXT,
            genre TEXT, year INTEGER, track_no INTEGER, duration REAL,
            folder TEXT, lyrics TEXT, mtime REAL, size INTEGER,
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
                "track_no,duration,folder,lyrics,mtime,size,added_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(path) DO UPDATE SET title=excluded.title,"
                "artist=excluded.artist,album=excluded.album,"
                "genre=excluded.genre,year=excluded.year,"
                "track_no=excluded.track_no,duration=excluded.duration,"
                "folder=excluded.folder,lyrics=excluded.lyrics,"
                "mtime=excluded.mtime,size=excluded.size",
                (info["path"], info["title"], info["artist"], info["album"],
                 info["genre"], info["year"], info["track_no"],
                 info["duration"], info["folder"], info["lyrics"],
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
    def all_tracks(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM tracks")]

    def track(self, path):
        row = self.conn.execute(
            "SELECT * FROM tracks WHERE path=?", (path,)).fetchone()
        return dict(row) if row else None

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
        return [dict(r) for r in rows]

    def favorites(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM tracks WHERE favorite=1 ORDER BY title")]

    def recent(self, limit=100):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM tracks WHERE last_played>0 "
            "ORDER BY last_played DESC LIMIT ?", (limit,))]

    def top_played(self, limit=100):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM tracks WHERE play_count>0 "
            "ORDER BY play_count DESC, last_played DESC LIMIT ?", (limit,))]

    def set_favorite(self, path, fav):
        self.conn.execute("UPDATE tracks SET favorite=? WHERE path=?",
                          (1 if fav else 0, path))
        self.conn.commit()

    def record_play(self, path):
        self.conn.execute(
            "UPDATE tracks SET play_count=play_count+1, last_played=? "
            "WHERE path=?", (time.time(), path))
        self.conn.commit()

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
        return [dict(r) for r in rows]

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
            "track_no=?,lyrics=? WHERE path=?",
            (info["title"], info["artist"], info["album"], info["genre"],
             info["year"], info["track_no"], info["lyrics"], path))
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
