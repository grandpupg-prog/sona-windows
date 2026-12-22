"""كلمات الأغاني: .lrc/.ttml/.qrc جنب الأغنية، أو مدمجة في التاجز."""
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


def _clock_ms(text):
    """'00:01:23.456' أو '83.456s' -> milliseconds."""
    text = (text or "").strip()
    if text.endswith("s"):
        try:
            return int(float(text[:-1]) * 1000)
        except ValueError:
            return None
    parts = text.split(":")
    try:
        nums = [float(x) for x in parts]
    except ValueError:
        return None
    total = 0.0
    for n in nums:
        total = total * 60 + n
    return int(total * 1000)


def parse_ttml(text):
    """كلمات TTML: كل <p begin=...> سطر بتوقيته."""
    import xml.etree.ElementTree as ET
    out = []
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return out
    for elem in root.iter():
        if elem.tag.rsplit("}", 1)[-1] != "p":
            continue
        begin = elem.get("begin")
        if begin is None:
            continue
        ms = _clock_ms(begin)
        line = "".join(elem.itertext()).strip()
        if ms is not None and line:
            out.append((ms, line))
    out.sort(key=lambda x: x[0])
    return out


_QRC_LINE = re.compile(r"\[(\d+),(\d+)\](.*)")


def parse_qrc(text):
    """كلمات QRC (QQ Music): [start_ms,duration]نص مع توقيتات كلمات
    بين قوسين بنشيلها ونحتفظ بتوقيت السطر."""
    out = []
    for raw in (text or "").splitlines():
        match = _QRC_LINE.match(raw.strip())
        if not match:
            continue
        line = re.sub(r"\(\d+,\d+\)", "", match.group(3)).strip()
        if line:
            out.append((int(match.group(1)), line))
    out.sort(key=lambda x: x[0])
    return out


def parse_any(text):
    """يجرّب LRC وبعده TTML وبعده QRC."""
    for parser in (parse_lrc, parse_ttml, parse_qrc):
        lines = parser(text)
        if lines:
            return lines
    return []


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
    for ext in (".lrc", ".LRC", ".ttml", ".TTML", ".qrc", ".QRC"):
        cand = base + ext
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
                lines = parse_any(f.read())
            if lines:
                return lines, True
        except OSError:
            pass
    if embedded and embedded.strip():
        # كلمات مدمجة ممكن تكون LRC هي كمان
        lines = parse_any(embedded)
        if lines:
            return lines, True
        plain = [ln.rstrip() for ln in embedded.strip().splitlines()]
        return plain, False
    return [], False
