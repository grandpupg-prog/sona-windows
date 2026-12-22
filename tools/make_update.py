"""يولّد تحديث صغير (كود بس) للنشر في الريبو: update/version.json
وupdate/code.b64 — نفس فكرة National ID Shield Lite.

التشغيل من جذر المشروع: python tools/make_update.py
بينشر باكدج sona بس (من غير أصول ولا مكتبات)، فالحجم عشرات
الكيلوبايت بدل EXE كامل.
"""
import base64
import hashlib
import io
import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from sona import VERSION  # noqa: E402


def main(notes=""):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        pkg = os.path.join(ROOT, "sona")
        for base, _dirs, files in os.walk(pkg):
            if "__pycache__" in base:
                continue
            for name in sorted(files):
                if name.endswith(".py"):
                    path = os.path.join(base, name)
                    zf.write(path, os.path.relpath(path, ROOT))
    blob = buffer.getvalue()
    out_dir = os.path.join(ROOT, "update")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "code.b64"), "wb") as f:
        f.write(base64.encodebytes(blob))
    meta = {"version": VERSION,
            "sha256": hashlib.sha256(blob).hexdigest(),
            "size": len(blob), "notes": notes}
    with open(os.path.join(out_dir, "version.json"), "w",
              encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print("update %s: %d bytes code, sha256 %s"
          % (VERSION, len(blob), meta["sha256"][:12]))


if __name__ == "__main__":
    main(" ".join(sys.argv[1:]))
