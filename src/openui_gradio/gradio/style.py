# SPDX-License-Identifier: MIT
"""The renderer's stylesheet and icon glyphs.

Layout and spacing follow OpenUI's component props (direction, gap, align, justify, variant). The
look stays Gradio's: colors and radii come from the active Gradio theme's CSS variables, so the
answer matches whatever theme the app uses, light or dark.
"""

from __future__ import annotations

from .slots import order_css

CSS = r"""
.oui-style { display: none !important; }
.oui-root { gap: var(--spacing-lg); }
.block.oui-turn-user { align-self: flex-end; max-width: 80%; background: var(--color-accent-soft); border-radius: var(--radius-xl);
  padding: 8px 14px !important; }
.oui-turn-user p { margin: 0 !important; }
.oui-turn-meta { opacity: .65; font-size: var(--text-sm); }
.oui-notice { opacity: .65; font-size: var(--text-sm); }
.oui-gap-none { gap: 0 !important; } .oui-gap-xs { gap: 4px !important; } .oui-gap-s { gap: 8px !important; }
.oui-gap-m { gap: 12px !important; } .oui-gap-l { gap: 20px !important; } .oui-gap-xl { gap: 28px !important; }
.oui-gap-2xl { gap: 40px !important; }
.oui-wrap { flex-wrap: wrap !important; }
.oui-align-start { align-items: flex-start !important; } .oui-align-center { align-items: center !important; }
.oui-align-end { align-items: flex-end !important; } .oui-align-stretch { align-items: stretch !important; }
.oui-justify-start { justify-content: flex-start !important; } .oui-justify-center { justify-content: center !important; }
.oui-justify-end { justify-content: flex-end !important; } .oui-justify-between { justify-content: space-between !important; }
.oui-justify-around { justify-content: space-around !important; } .oui-justify-evenly { justify-content: space-evenly !important; }
.oui-card { border-radius: var(--radius-xl) !important; }
.oui-card.oui-sunk { background: var(--background-fill-secondary) !important; box-shadow: none !important; }
.oui-card.oui-clear { background: transparent !important; border-color: transparent !important; box-shadow: none !important; }
.oui-card-header h3 { margin-bottom: 2px !important; }
.oui-card-header p { opacity: .75; margin-top: 0 !important; }
.oui-text-small p { font-size: var(--text-sm) !important; } .oui-text-large p { font-size: var(--text-xl) !important; }
.oui-text-small-heavy p { font-size: var(--text-sm) !important; font-weight: 600; }
.oui-text-large-heavy p { font-size: var(--text-xxl) !important; font-weight: 700; line-height: 1.2; }
.block.oui-callout { border-radius: var(--radius-lg); padding: 10px 14px !important; border-left: 4px solid var(--color-accent); }
.block.oui-callout p { margin: 2px 0 !important; }
.block.oui-v-info { background: color-mix(in srgb, #3b82f6 12%, transparent); border-left-color: #3b82f6; }
.block.oui-v-warning { background: color-mix(in srgb, #f59e0b 14%, transparent); border-left-color: #f59e0b; }
.block.oui-v-error, .block.oui-v-danger { background: color-mix(in srgb, #ef4444 12%, transparent); border-left-color: #ef4444; }
.block.oui-v-success { background: color-mix(in srgb, #22c55e 12%, transparent); border-left-color: #22c55e; }
.block.oui-v-neutral { background: var(--background-fill-secondary); border-left-color: var(--border-color-primary); }
.oui-steps ol { padding-left: 1.4em; } .oui-steps li { margin-bottom: 6px; }
.oui-carousel { flex-wrap: nowrap !important; overflow-x: auto; scroll-snap-type: x mandatory; padding-bottom: 6px; }
.oui-carousel > * { scroll-snap-align: start; flex: 0 0 min(320px, 85%) !important; }
.oui-grid { flex-wrap: wrap !important; }
.oui-grid > * { flex: 1 1 220px !important; min-width: 200px !important; }
.oui-metric p { margin: 0 !important; }
.oui-metric strong { font-size: var(--text-xl); }
.oui-up { color: #16a34a; font-weight: 600; } .oui-down { color: #dc2626; font-weight: 600; }
.oui-control { gap: 2px !important; }
.oui-sep { border: none; border-top: 1px solid var(--border-color-primary); margin: 4px 0; }
.oui-sep-vertical { border: none; border-left: 1px solid var(--border-color-primary); min-height: 24px; }
.oui-field-error p { color: #dc2626 !important; font-size: var(--text-sm) !important; margin: -4px 0 4px !important; }
.oui-hint p { opacity: .7; font-size: var(--text-sm) !important; margin: -2px 0 2px !important; }
.oui-chips .wrap label, .oui-option-cards .wrap label { border-radius: 999px !important; }
.oui-option-cards .wrap label { border-radius: var(--radius-lg) !important; padding: 10px 14px !important; }
.oui-modal { position: fixed !important; z-index: 1000; left: 50%; top: 12vh; transform: translateX(-50%);
  width: min(640px, 92vw); max-height: 76vh; overflow: auto; box-shadow: 0 0 0 100vmax rgba(0, 0, 0, .45) !important; }
.oui-modal.oui-size-sm { width: min(420px, 92vw); } .oui-modal.oui-size-lg { width: min(900px, 94vw); }
.oui-modal-bar { align-items: center !important; }
.oui-modal-bar button { flex: 0 0 auto !important; min-width: 40px !important; }
.oui-unknown p { font-family: var(--font-mono); font-size: var(--text-sm) !important; opacity: .8;
  border: 1px dashed var(--border-color-primary); padding: 4px 8px; border-radius: var(--radius-md); }
.oui-stream-note { opacity: .6; font-size: var(--text-sm); }
.oui-steps { opacity: .8; font-family: var(--font-mono); }
.oui-followups { flex-wrap: wrap !important; }
.oui-followups button { flex: 0 1 auto !important; }
.oui-image img { max-width: 100%; border-radius: var(--radius-lg); }
.oui-tags { padding: 0 !important; }
.oui-badge p { font-size: var(--text-sm) !important; opacity: .8; }
.oui-errors pre { max-height: 320px; overflow: auto; }
.oui-table, .oui-table * { font-family: var(--font) !important; }
.oui-tabbar { padding: 0 !important; }
.oui-tabbar .wrap { gap: 0 !important; flex-wrap: wrap !important; border-bottom: 1px solid var(--border-color-primary); }
.oui-tabbar label { background: transparent !important; border: none !important; border-bottom: 2px solid transparent !important;
  border-radius: 0 !important; box-shadow: none !important; padding: 8px 14px !important; margin-bottom: -1px; }
.oui-tabbar label.selected { border-bottom-color: var(--color-accent) !important; color: var(--color-accent) !important; }
.oui-tabbar input[type=radio] { display: none !important; }
.oui-tab-panel { padding-top: 4px; }
button.oui-btn { flex: 0 0 auto !important; width: auto !important; min-width: 0 !important; align-self: flex-start;
  padding-left: 18px !important; padding-right: 18px !important; }
.block.oui-tags { flex: 0 0 auto !important; width: auto !important; min-width: 0 !important; }
.oui-chip { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: var(--text-sm); line-height: 1.6;
  background: var(--background-fill-secondary); border: 1px solid var(--border-color-primary); }
.oui-chip-info { background: color-mix(in srgb, #3b82f6 14%, transparent); border-color: transparent; }
.oui-chip-success { background: color-mix(in srgb, #22c55e 16%, transparent); border-color: transparent; }
.oui-chip-warning { background: color-mix(in srgb, #f59e0b 18%, transparent); border-color: transparent; }
.oui-chip-danger { background: color-mix(in srgb, #ef4444 14%, transparent); border-color: transparent; }
.oui-sources p { font-size: var(--text-sm) !important; opacity: .85; }
"""

CSS += order_css()
STYLE_TAG = f"<style>{CSS}</style>"

# Icon names the OpenUI libraries use (lucide) as Unicode glyphs; Gradio has no icon component.
ICONS = {
    "dollar-sign": "💲",
    "currency": "💲",
    "money": "💰",
    "wallet": "👛",
    "credit-card": "💳",
    "receipt": "🧾",
    "shopping-cart": "🛒",
    "shopping-bag": "🛍️",
    "cart": "🛒",
    "package": "📦",
    "truck": "🚚",
    "store": "🏪",
    "users": "👥",
    "user": "👤",
    "user-plus": "👤",
    "heart": "❤️",
    "star": "⭐",
    "thumbs-up": "👍",
    "trending-up": "📈",
    "trending-down": "📉",
    "bar-chart": "📊",
    "chart": "📊",
    "pie-chart": "📊",
    "activity": "📈",
    "calendar": "📅",
    "clock": "🕒",
    "timer": "⏱️",
    "alarm-clock": "⏰",
    "check": "✓",
    "check-circle": "✅",
    "x": "✕",
    "x-circle": "❌",
    "alert-triangle": "⚠️",
    "alert-circle": "⚠️",
    "info": "ℹ️",
    "help-circle": "❓",
    "bell": "🔔",
    "mail": "✉️",
    "phone": "📞",
    "message-circle": "💬",
    "message-square": "💬",
    "send": "📨",
    "map-pin": "📍",
    "map": "🗺️",
    "globe": "🌐",
    "home": "🏠",
    "building": "🏢",
    "plane": "✈️",
    "car": "🚗",
    "train": "🚆",
    "sun": "☀️",
    "moon": "🌙",
    "cloud": "☁️",
    "cloud-rain": "🌧️",
    "snowflake": "❄️",
    "zap": "⚡",
    "flame": "🔥",
    "file": "📄",
    "file-text": "📄",
    "folder": "📁",
    "book": "📘",
    "book-open": "📖",
    "bookmark": "🔖",
    "settings": "⚙️",
    "tool": "🛠️",
    "wrench": "🔧",
    "lock": "🔒",
    "unlock": "🔓",
    "key": "🔑",
    "shield": "🛡️",
    "search": "🔍",
    "filter": "🔎",
    "download": "⬇️",
    "upload": "⬆️",
    "link": "🔗",
    "external-link": "↗️",
    "plus": "+",
    "minus": "−",
    "edit": "✏️",
    "pencil": "✏️",
    "trash": "🗑️",
    "copy": "📋",
    "share": "↗️",
    "play": "▶️",
    "pause": "⏸️",
    "music": "🎵",
    "video": "🎬",
    "camera": "📷",
    "image": "🖼️",
    "mic": "🎤",
    "cpu": "🖥️",
    "server": "🗄️",
    "database": "🗄️",
    "code": "⌨️",
    "terminal": "⌨️",
    "git-branch": "🌿",
    "award": "🏆",
    "trophy": "🏆",
    "gift": "🎁",
    "target": "🎯",
    "flag": "🚩",
    "rocket": "🚀",
    "sparkles": "✨",
    "coffee": "☕",
    "utensils": "🍴",
    "apple": "🍎",
    "leaf": "🍃",
    "droplet": "💧",
    "battery": "🔋",
    "wifi": "📶",
    "graduation-cap": "🎓",
    "briefcase": "💼",
    "clipboard": "📋",
    "list": "📋",
    "grid": "▦",
    "layers": "🗂️",
    "arrow-up": "↑",
    "arrow-down": "↓",
    "arrow-right": "→",
    "arrow-left": "←",
    "chevron-right": "›",
    "smile": "🙂",
    "eye": "👁️",
    "dumbbell": "🏋️",
    "bed": "🛏️",
    "stethoscope": "🩺",
    "pill": "💊",
    "circle-check": "✅",
    "badge-check": "✅",
    "check-check": "✅",
    "circle-x": "❌",
    "circle-alert": "⚠️",
    "alert": "⚠️",
    "triangle-alert": "⚠️",
    "octagon-alert": "⛔",
    "ban": "⛔",
    "crown": "👑",
    "piggy-bank": "🐷",
    "banknote": "💵",
    "coins": "🪙",
    "percent": "%",
    "calculator": "🧮",
    "scale": "⚖️",
    "smartphone": "📱",
    "laptop": "💻",
    "monitor": "🖥️",
    "tablet": "📱",
    "keyboard": "⌨️",
    "mouse": "🖱️",
    "printer": "🖨️",
    "headphones": "🎧",
    "gamepad": "🎮",
    "wind": "💨",
    "thermometer": "🌡️",
    "umbrella": "☂️",
    "footprints": "👣",
    "box": "📦",
    "boxes": "📦",
    "archive": "🗃️",
    "inbox": "📥",
    "feather": "🪶",
    "frown": "🙁",
    "meh": "😐",
    "laugh": "😄",
    "hourglass": "⏳",
    "git-pull-request": "🔀",
    "git-merge": "🔀",
    "git-commit": "🔘",
    "circle-dot": "🔘",
    "circle": "⚪",
    "square": "⬜",
    "house": "🏠",
    "flower": "🌸",
    "plug": "🔌",
    "pen-tool": "🖊️",
    "pen": "🖊️",
    "disc": "💿",
    "fuel": "⛽",
    "network": "🕸️",
    "wheat": "🌾",
    "armchair": "🪑",
    "sofa": "🛋️",
    "wine": "🍷",
    "beer": "🍺",
    "milk": "🥛",
    "glass-water": "🥛",
    "cup-soda": "🥤",
    "egg": "🥚",
    "salad": "🥗",
    "pizza": "🍕",
    "cake": "🍰",
    "cookie": "🍪",
    "carrot": "🥕",
    "fish": "🐟",
    "beef": "🥩",
    "palette": "🎨",
    "brush": "🖌️",
    "sliders": "🎚️",
    "film": "🎞️",
    "tv": "📺",
    "radio": "📻",
    "rotate": "🔄",
    "refresh": "🔄",
    "repeat": "🔁",
    "gauge": "🧭",
    "compass": "🧭",
    "brain": "🧠",
    "scroll": "📜",
    "sword": "⚔️",
    "goal": "🥅",
    "handshake": "🤝",
    "life-buoy": "🛟",
    "gem": "💎",
    "diamond": "💎",
    "medal": "🏅",
    "ticket": "🎟️",
    "tag": "🏷️",
    "tags": "🏷️",
    "lightbulb": "💡",
    "lamp": "💡",
    "puzzle": "🧩",
    "dice": "🎲",
    "anchor": "⚓",
    "ship": "🚢",
    "bike": "🚲",
    "bus": "🚌",
    "baby": "👶",
    "dog": "🐕",
    "cat": "🐈",
    "bug": "🐞",
    "factory": "🏭",
    "hospital": "🏥",
    "school": "🏫",
    "library": "🏛️",
    "landmark": "🏛️",
    "mountain": "⛰️",
    "tree": "🌳",
    "trees": "🌲",
    "sprout": "🌱",
    "recycle": "♻️",
    "trash-2": "🗑️",
    "mail-open": "📭",
    "at-sign": "@",
    "hash": "#",
    "calendar-days": "📅",
    "history": "🕘",
    "log-in": "↪️",
    "log-out": "↩️",
    "power": "⏻",
    "rss": "📡",
    "satellite": "🛰️",
    "atom": "⚛️",
    "flask": "⚗️",
    "microscope": "🔬",
    "test-tube": "🧪",
    "syringe": "💉",
    "heart-pulse": "💓",
    "accessibility": "♿",
    "languages": "🈯",
    "volume": "🔊",
    "bell-ring": "🔔",
    "megaphone": "📣",
    "newspaper": "📰",
    "notebook": "📓",
    "presentation": "📽️",
    "chart-line": "📈",
    "chart-bar": "📊",
    "chart-pie": "📊",
    "line-chart": "📈",
    "chart-column": "📊",
    "lock-keyhole": "🔒",
    "fingerprint": "🫆",
    "scan": "🔍",
    "qr-code": "🔳",
    "sunrise": "🌅",
    "sunset": "🌇",
}


def icon_glyph(name: object) -> str:
    """A glyph for a lucide icon name, or a neutral dot for names without one.

    Lucide names compose words (``circle-dollar-sign``, ``gamepad-2``): the longest run of words that
    names a known icon wins, so variants reuse their base glyph.
    """
    if not isinstance(name, str):
        return ""
    key = name.strip().lower().removeprefix("lucide-").replace("_", "-").replace(" ", "-")
    if key in ICONS:
        return ICONS[key]
    words = [w for w in key.split("-") if w and not w.isdigit()]
    for candidate in (words, [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]):
        for size in range(len(candidate), 0, -1):
            for start in range(len(candidate) - size + 1):
                glyph = ICONS.get("-".join(candidate[start : start + size]))
                if glyph is not None:
                    return glyph
    return "•"
