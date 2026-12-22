"""فحص تحديثات المطور: نسأل GitHub عن أحدث إصدار مستقر من Sona الأصلي
ونقارنه بالـbaseline المدمج، ولو فيه أحدث نبلّغ المستخدم إن نسخة
الويندوز محتاجة تحديث عشان تواكبه. نفس المنطق لريبو الويندوز نفسه.

كل الدوال هنا قابلة للاختبار من غير نت: جلب البيانات بيعدي من
دالة fetch_json قابلة للاستبدال في الاختبارات.
"""
import json
import re
import urllib.request

from . import UPSTREAM_BASELINE, UPSTREAM_REPO, VERSION, WINDOWS_REPO

USER_AGENT = "SonaWindows/" + VERSION + " (+https://github.com/" + WINDOWS_REPO + ")"
_PRE = ("alpha", "beta", "rc", "pre", "dev", "snapshot")


def parse_version(text):
    """'v1.12.5' -> (1, 12, 5). بيرجع None لو مش رقم إصدار مفهوم."""
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)*)", str(text).strip().lstrip("vV"))
    if not m:
        return None
    return tuple(int(p) for p in m.group(1).split("."))


def is_prerelease_tag(text):
    s = str(text or "").lower()
    return any(p in s for p in _PRE)


def compare_versions(a, b):
    """-1 لو a أقدم، 0 لو متساويين، 1 لو a أحدث. الإصدارات التجريبية
    (beta/alpha/rc) أقدم من نفس الرقم المستقر."""
    pa, pb = parse_version(a), parse_version(b)
    if pa is None or pb is None:
        return 0
    n = max(len(pa), len(pb))
    pa = pa + (0,) * (n - len(pa))
    pb = pb + (0,) * (n - len(pb))
    if pa != pb:
        return 1 if pa > pb else -1
    pre_a, pre_b = is_prerelease_tag(a), is_prerelease_tag(b)
    if pre_a == pre_b:
        return 0
    return -1 if pre_a else 1


def is_newer(candidate, baseline):
    return compare_versions(candidate, baseline) > 0


def pick_latest_stable(releases):
    """من قائمة releases بتاعة GitHub API يختار أحدث إصدار مستقر
    (مش draft ومش prerelease). بيرجع dict فيه version/url/name أو None."""
    best = None
    for rel in releases or []:
        if rel.get("draft") or rel.get("prerelease"):
            continue
        tag = rel.get("tag_name") or ""
        if is_prerelease_tag(tag) or parse_version(tag) is None:
            continue
        cand = {
            "version": tag.lstrip("vV"),
            "url": rel.get("html_url") or "",
            "name": rel.get("name") or tag,
            "published_at": rel.get("published_at") or "",
        }
        if best is None or compare_versions(cand["version"], best["version"]) > 0:
            best = cand
    return best


def fetch_json(url, timeout=8):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def latest_stable_release(repo, fetch=fetch_json):
    """أحدث إصدار مستقر لريبو. بيجرّب /releases/latest الأول، ولو فشل
    (أو طلع prerelease) بيجيب القائمة ويفلتر. بيرجع None عند أي فشل."""
    try:
        rel = fetch("https://api.github.com/repos/%s/releases/latest" % repo)
        if isinstance(rel, dict) and not rel.get("prerelease") \
                and not is_prerelease_tag(rel.get("tag_name")):
            picked = pick_latest_stable([rel])
            if picked:
                return picked
    except Exception:
        pass
    try:
        rels = fetch("https://api.github.com/repos/%s/releases?per_page=30" % repo)
        if isinstance(rels, list):
            return pick_latest_stable(rels)
    except Exception:
        pass
    return None


def check_upstream(fetch=fetch_json, baseline=UPSTREAM_BASELINE,
                   snoozed_version=""):
    """يرجع dict الإشعار لو المطور نزّل إصدار أحدث من الـbaseline
    والمستخدم ما أجّلش الإصدار ده بالذات، وإلا None."""
    latest = latest_stable_release(UPSTREAM_REPO, fetch)
    if not latest:
        return None
    if not is_newer(latest["version"], baseline):
        return None
    if snoozed_version and not is_newer(latest["version"], snoozed_version):
        return None
    latest = dict(latest)
    latest["kind"] = "upstream"
    latest["baseline"] = baseline
    return latest


def check_windows_release(fetch=fetch_json, current=VERSION,
                          snoozed_version=""):
    """نفس الفكرة لريبو الويندوز نفسه: فيه نسخة ويندوز أحدث؟"""
    latest = latest_stable_release(WINDOWS_REPO, fetch)
    if not latest:
        return None
    if not is_newer(latest["version"], current):
        return None
    if snoozed_version and not is_newer(latest["version"], snoozed_version):
        return None
    latest = dict(latest)
    latest["kind"] = "windows"
    latest["baseline"] = current
    return latest
