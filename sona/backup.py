"""نسخ احتياطي واستعادة: بلاي ليست/مفضلة/سجل/إعدادات/تنزيلات/قنوات
في ملف zip واحد فيه backup.json. الاستعادة بتضيف على الموجود
وما بتمسحش حاجة، زي الأصلي.

ملحوظة صريحة: النسخة دي مش مشفرة بكلمة سر (مفيش مكتبة تشفير
خفيفة في بايثون القياسية)، ومفيش Google Drive (محتاج OAuth) —
النسخ المحلي والمجدول عند الفتح موجودين.
"""
import json
import os
import time
import zipfile

FORMAT = "sona-windows-backup"
VERSION = 1


def collect(library):
    tracks = library.all_tracks()
    playlists = []
    for pl in library.playlists():
        playlists.append({"name": pl["name"],
                          "paths": library.playlist_paths(pl["id"])})
    settings = {}
    for row in library.conn.execute("SELECT key,value FROM settings"):
        try:
            settings[row["key"]] = json.loads(row["value"])
        except (ValueError, TypeError):
            settings[row["key"]] = row["value"]
    return {
        "format": FORMAT, "version": VERSION,
        "created_at": time.time(),
        "playlists": playlists,
        "favorites": [t["path"] for t in tracks if t.get("favorite")],
        "history": [{"path": t["path"],
                     "play_count": t.get("play_count") or 0,
                     "last_played": t.get("last_played") or 0}
                    for t in tracks if t.get("play_count")],
        "settings": settings,
        "downloads": library.downloads(limit=1000),
        "channels": library.followed_channels(),
    }


def export_backup(library, file_path):
    data = collect(library)
    with zipfile.ZipFile(file_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("backup.json",
                    json.dumps(data, ensure_ascii=False, indent=1))
    return data


def import_backup(library, file_path):
    """يستعيد بالإضافة على الموجود. بيرجع ملخص بالأعداد."""
    with zipfile.ZipFile(file_path) as zf:
        data = json.loads(zf.read("backup.json").decode("utf-8"))
    if data.get("format") != FORMAT:
        raise ValueError("الملف ده مش نسخة احتياطية من Sona Windows")
    summary = {"playlists": 0, "playlist_tracks": 0, "favorites": 0,
               "history": 0, "settings": 0, "downloads": 0, "channels": 0}
    known = {t["path"] for t in library.all_tracks()}
    for pl in data.get("playlists") or []:
        pid = library.create_playlist(pl["name"])
        paths = [p for p in pl.get("paths") or [] if p in known]
        summary["playlist_tracks"] += library.add_to_playlist(pid, paths)
        summary["playlists"] += 1
    for path in data.get("favorites") or []:
        if path in known:
            library.set_favorite(path, True)
            summary["favorites"] += 1
    for item in data.get("history") or []:
        if item.get("path") in known:
            library.conn.execute(
                "UPDATE tracks SET play_count=MAX(play_count,?),"
                "last_played=MAX(last_played,?) WHERE path=?",
                (item.get("play_count") or 0, item.get("last_played") or 0,
                 item["path"]))
            summary["history"] += 1
    library.conn.commit()
    for key, value in (data.get("settings") or {}).items():
        library.set_setting(key, value)
        summary["settings"] += 1
    existing_urls = {(d["url"], d["path"]) for d in library.downloads(1000)}
    for record in data.get("downloads") or []:
        if (record.get("url"), record.get("path")) not in existing_urls:
            library.add_download(record)
            summary["downloads"] += 1
    for channel in data.get("channels") or []:
        library.add_channel(channel.get("name"), channel.get("url"))
        summary["channels"] += 1
    return summary


def backup_due(library, now=None):
    """النسخ المجدول: daily/weekly عند الفتح لو معاده جه."""
    mode = library.get_setting("backup_schedule", "off")
    if mode not in ("daily", "weekly"):
        return False
    last = library.get_setting("last_backup_at", 0) or 0
    interval = 86400 if mode == "daily" else 7 * 86400
    return (now or time.time()) - last >= interval


def scheduled_backup(library):
    folder = library.get_setting("backup_folder", "") or \
        os.path.join(library.data_dir, "backups")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "sona-backup-latest.zip")
    export_backup(library, path)
    library.set_setting("last_backup_at", time.time())
    return path
