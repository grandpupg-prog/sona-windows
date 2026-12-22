"""كلمات الأغاني: ملف .lrc متزامن جنب الأغنية، أو كلمات مدمجة في التاجز."""
import os
import re

_STAMP = re.compile(r"\[(\d+):(\d{1,2})(?:[.:](\d{1,3}))?\]")


def parse_lrc(text):
    """يرجع قائمة [(milliseconds, line)] مرتبة بالوقت.
    السطور من غير توقيت بتتتجاهل، والسطر الواحد ممكن يكون ليه أكتر
    من توقيت (كورس بيتكرر)."""
    out = []
    for raw in (text or "").splitlines():
        stamps = list(_STAMP.finditer(raw))
        if not stamps:
            continue
        line = _STAMP.sub("", raw).strip()
        for m in stamps:
            minutes, seconds = int(m.group(1)), int(m.group(2))
            frac = m.group(3) or "0"
            ms = int(frac.ljust(3, "0")[:3])
            out.append(((minutes * 60 + seconds) * 1000 + ms, line))
    out.sort(key=lambda x: x[0])
    return out


def current_line_index(lines, position_ms):
    """رقم السطر الحالي عند موضع التشغيل، أو -1 قبل أول سطر."""
    idx = -1
    for i, (t, _line) in enumerate(lines):
        if t <= position_ms:
            idx = i
        else:
            break
    return idx


def sidecar_lrc_path(track_path):
    base, _ext = os.path.splitext(track_path)
    for cand in (base + ".lrc", base + ".LRC"):
        if os.path.isfile(cand):
            return cand
    return None


def load_lyrics(track_path, embedded=""):
    """يرجع (lines, synced): lines قائمة (ms, text) لو متزامنة،
    أو قائمة نصوص عادية لو مدمجة من غير توقيت."""
    lrc = sidecar_lrc_path(track_path)
    if lrc:
        try:
            with open(lrc, "r", encoding="utf-8-sig", errors="replace") as f:
                lines = parse_lrc(f.read())
            if lines:
                return lines, True
        except OSError:
            pass
    if embedded and embedded.strip():
        # كلمات مدمجة ممكن تكون LRC هي كمان
        lines = parse_lrc(embedded)
        if lines:
            return lines, True
        plain = [ln.rstrip() for ln in embedded.strip().splitlines()]
        return plain, False
    return [], False
