"""استيراد وتصدير بلاي ليست M3U/M3U8."""
import os


def export_m3u(tracks, file_path):
    """tracks: قائمة dicts فيها path/title/artist/duration."""
    lines = ["#EXTM3U"]
    for t in tracks:
        dur = int(t.get("duration") or -1)
        label = t.get("title") or os.path.basename(t["path"])
        if t.get("artist"):
            label = "%s - %s" % (t["artist"], label)
        lines.append("#EXTINF:%d,%s" % (dur, label))
        lines.append(t["path"])
    with open(file_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return len(tracks)


def import_m3u(file_path):
    """يرجع قائمة مسارات مطلقة موجودة فعلاً على القرص، بالترتيب.
    المسارات النسبية بتتحل بالنسبة لمكان ملف الـM3U."""
    base = os.path.dirname(os.path.abspath(file_path))
    out = []
    with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.lower().startswith(("http://", "https://")):
                continue  # أوفلاين بس
            path = line if os.path.isabs(line) else os.path.join(base, line)
            path = os.path.normpath(path)
            if os.path.isfile(path) and path not in out:
                out.append(path)
    return out
