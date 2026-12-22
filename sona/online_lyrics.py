"""كلمات أونلاين من LRCLIB (مجاني، من غير مفتاح API).

بيتستخدم بس لما المستخدم يطلب، والنتيجة ممكن تتكتب في تاجز الملف
أو تتحفظ ملف .lrc جنبه.
"""
import json
import urllib.parse
import urllib.request

API = "https://lrclib.net/api"
USER_AGENT = "SonaWindows/1.1 (unofficial Windows player)"


def _fetch_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def search_lyrics(title, artist="", album="", duration=0, fetch=None):
    """يدوّر ويرجع أفضل نتيجة dict فيه synced/plain أو None."""
    fetch = fetch or _fetch_json
    params = {"track_name": title, "artist_name": artist}
    if album:
        params["album_name"] = album
    if duration:
        params["duration"] = int(duration)
    try:
        results = fetch(API + "/search?" + urllib.parse.urlencode(params))
    except Exception:
        return None
    if not isinstance(results, list) or not results:
        return None
    return pick_best(results, title, artist, duration)


def pick_best(results, title, artist="", duration=0):
    """يختار أقرب نتيجة: كلمات متزامنة أولاً، وبعدها تطابق العنوان
    والفنان والمدة."""
    def score(item):
        s = 0
        if item.get("syncedLyrics"):
            s += 100
        if (item.get("trackName") or "").strip().lower() == \
                (title or "").strip().lower():
            s += 40
        if artist and (item.get("artistName") or "").strip().lower() == \
                artist.strip().lower():
            s += 30
        if duration and item.get("duration"):
            diff = abs(float(item["duration"]) - float(duration))
            s += max(0, 20 - diff)
        if item.get("plainLyrics"):
            s += 5
        return s
    best = max(results, key=score)
    synced = (best.get("syncedLyrics") or "").strip()
    plain = (best.get("plainLyrics") or "").strip()
    if not synced and not plain:
        return None
    return {"synced": synced, "plain": plain,
            "title": best.get("trackName") or title,
            "artist": best.get("artistName") or artist,
            "source": "LRCLIB"}
