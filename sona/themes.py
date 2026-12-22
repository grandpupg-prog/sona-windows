"""ثيمات ألوان Sona Windows — تختار من الإعدادات وتتطبق فوراً.

كل ثيم: خلفية/لوحة/كارت/نص/باهت/خط + لون مميز (accent). لون صورة
الألبوم الديناميكي يقدر يفضل شغال فوق أي ثيم (بيبدّل الـaccent بس)
أو يتقفل من الإعدادات فيبقى لون الثيم نفسه هو الثابت.
"""

# ترتيب العرض في الإعدادات
THEME_ORDER = ["dark_blue", "purple", "green", "sunset", "pink", "light"]

THEMES = {
    "dark_blue": {
        "label": "🌌 غامق أزرق",
        "bg": "#10141d", "panel": "#171d2b", "card": "#141926",
        "text": "#f2f5fb", "muted": "#98a4bb", "line": "#26314a",
        "accent": (24, 119, 242),
    },
    "purple": {
        "label": "🔮 بنفسجي",
        "bg": "#161021", "panel": "#211736", "card": "#1c1330",
        "text": "#f5f0ff", "muted": "#b3a6d6", "line": "#382a5c",
        "accent": (139, 92, 246),
    },
    "green": {
        "label": "🌿 أخضر",
        "bg": "#0e1a14", "panel": "#16261d", "card": "#12211a",
        "text": "#eefbf3", "muted": "#9dbfab", "line": "#274435",
        "accent": (34, 197, 94),
    },
    "sunset": {
        "label": "🌇 برتقالي غروب",
        "bg": "#1d130d", "panel": "#2a1c12", "card": "#241811",
        "text": "#fff6ec", "muted": "#c9ab90", "line": "#4a3220",
        "accent": (249, 115, 22),
    },
    "pink": {
        "label": "🌸 وردي",
        "bg": "#1e1018", "panel": "#2c1824", "card": "#26141f",
        "text": "#fff0f6", "muted": "#d3a6bc", "line": "#4d2a3d",
        "accent": (236, 72, 153),
    },
    "light": {
        "label": "☀️ فاتح",
        "bg": "#f4f4f7", "panel": "#e9e9ef", "card": "#ffffff",
        "text": "#17171c", "muted": "#5a5a66", "line": "#d4d4de",
        "accent": (24, 119, 242),
    },
}

DEFAULT_THEME = "dark_blue"
# أسماء قديمة من قبل الثيمات المتعددة
_LEGACY = {"dark": "dark_blue"}


def normalize_theme(name):
    name = _LEGACY.get(name, name)
    return name if name in THEMES else DEFAULT_THEME


def get_theme(name):
    return THEMES[normalize_theme(name)]


def theme_choices():
    """[(key, label)] بترتيب العرض."""
    return [(key, THEMES[key]["label"]) for key in THEME_ORDER]
