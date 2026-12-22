"""فحص يومي: هل مطور Sona الأصلي نزّل إصدار مستقر أحدث من الـbaseline؟

بيشتغل في GitHub Actions (workflow upstream-check.yml). لو فيه أحدث
ومفيش Issue مفتوح بنفس العنوان، يفتح Issue عشان يوصل إشعار بالإيميل.
بيستخدم GITHUB_TOKEN اللي Actions بيدهوله، من غير أي أسرار إضافية.
"""
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sona import updater  # noqa: E402


def api(method, path, token, payload=None):
    req = urllib.request.Request(
        "https://api.github.com" + path,
        method=method,
        data=json.dumps(payload).encode() if payload else None,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "User-Agent": updater.USER_AGENT,
            "Content-Type": "application/json",
        })
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "upstream.json"), encoding="utf-8") as f:
        config = json.load(f)
    baseline = config["baseline"]
    repo = config["upstream_repo"]

    latest = updater.latest_stable_release(repo)
    if not latest:
        print("معرفناش نجيب إصدارات %s، هنعدي المرة دي." % repo)
        return 0
    print("أحدث مستقر عند المطور: %s — الـbaseline عندنا: %s"
          % (latest["version"], baseline))
    if not updater.is_newer(latest["version"], baseline):
        print("إحنا مواكبين، مفيش حاجة تتعمل.")
        return 0

    token = os.environ.get("GITHUB_TOKEN", "")
    this_repo = os.environ.get("GITHUB_REPOSITORY", "")
    title = "المطور نزّل Sona %s — نسخة الويندوز محتاجة تحديث" \
        % latest["version"]
    if not token or not this_repo:
        print("فيه إصدار أحدث بس مفيش GITHUB_TOKEN/GITHUB_REPOSITORY "
              "عشان نفتح Issue.")
        return 0
    issues = api("GET", "/repos/%s/issues?state=open&per_page=100"
                 % this_repo, token)
    if any(i.get("title") == title for i in issues):
        print("فيه Issue مفتوح بنفس العنوان، مش هنكرر.")
        return 0
    body = (
        "مطور Sona الأصلي نزّل إصدار مستقر جديد: **%s**\n\n"
        "- صفحة الإصدار: %s\n"
        "- نسخة الويندوز دي مواكبة: **%s** (من `upstream.json`)\n\n"
        "المطلوب: مراجعة تغييرات الإصدار الجديد، تحديث نسخة الويندوز "
        "لو فيه مزايا/إصلاحات تخصنا، وبعدين رفع الـbaseline في "
        "`upstream.json` و`sona/__init__.py` مع بعض وقفل الـIssue ده."
        % (latest["version"], latest["url"], baseline))
    created = api("POST", "/repos/%s/issues" % this_repo, token,
                  {"title": title, "body": body})
    print("فتحنا Issue: %s" % created.get("html_url"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
