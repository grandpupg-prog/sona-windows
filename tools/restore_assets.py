"""يفك أيقونات assets من ملفات .b64 (الريبو بيخزنها نص عشان الرفع)."""
import base64
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
for name in ("icon.png", "icon.ico"):
    src = ASSETS / (name + ".b64")
    if src.exists():
        (ASSETS / name).write_bytes(base64.b64decode(src.read_text()))
        print("restored", name)
