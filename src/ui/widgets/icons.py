"""Line icons (Lucide, ISC licence) and the Genshin Dialogue Translator star mark, rendered from SVG.

Instead of shipping image files, the icons are stored here as SVG markup and
rendered at runtime in whatever colour is needed. That way the same glyph can be
drawn grey, white, or gold to match the theme and the widget state.

Where they appear:
- `line_icon`: the gear and padlock buttons in the header (via `IconButton`) and
  the eye on the translation panel's "reveal" button.
- `star_mark`: the gold star logo at the far left of the header.
- `app_icon` / `app_icon_pixmap`: Dock and window icon (gilt star on the slate square).
- `write_svg`: saves an icon to disk so Qt stylesheets can reference it with
  `url(...)`, e.g. the chevron on the HUD language drop-down (see
  `icon_url` in `src/theme/hud_style.py`).
"""

from __future__ import annotations

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

# Inner SVG elements of each Lucide icon, keyed by icon name. They are drawn on
# Lucide's standard 24x24 grid and contain only geometry; stroke colour and width
# are supplied by the <svg> wrapper in svg_markup().
LUCIDE_PATHS = {
    "settings": (
        '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0'
        "l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51"
        "a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08"
        "a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18"
        "a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39"
        "a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09"
        "a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25"
        'a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>'
    ),
    "lock": '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "lock-open": '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>',
    "eye": (
        '<path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696'
        ' 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/>'
    ),
    "chevron-down": '<path d="m6 9 6 6 6-6"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "power": '<path d="M12 2v10"/><path d="M18.4 6.6a9 9 0 1 1-12.77.04"/>',
    # A speech bubble: the "waiting for dialogue" card.
    "message-square": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    # An open book: the vocabulary journal.
    "book-open": (
        '<path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4'
        ' 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>'
    ),
    # A loudspeaker: listen to a word or line.
    "volume-2": (
        '<path d="M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3'
        'a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z"/>'
        '<path d="M16 9a5 5 0 0 1 0 6"/><path d="M19.364 18.364a9 9 0 0 0 0-12.728"/>'
    ),
    # A cross: stop playing.
    "x": '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    # A star outline: save a word to the journal.
    "star": (
        '<path d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.123 2.123 0 0 0 1.595 1.16l5.166.756'
        'a.53.53 0 0 1 .294.904l-3.736 3.638a2.123 2.123 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56'
        'l-4.618-2.428a2.122 2.122 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139'
        'a2.122 2.122 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.122 2.122 0 0 0 1.597-1.16z"/>'
    ),
}

# The app's four-pointed star logo, filled rather than stroked. `{c}` is a
# str.format placeholder for the fill colour. The second sub-path is a small
# diamond in the centre; with fill-rule="evenodd" it is cut out of the star,
# leaving a hollow core.
STAR_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<path fill="{c}" fill-rule="evenodd" d="M12 0.5 13.7 10.3 19.5 12 13.7 13.7'
    " 12 23.5 10.3 13.7 4.5 12 10.3 10.3Z"
    ' M12 9.6 12.9 12 12 14.4 11.1 12Z"/></svg>'
)


def svg_markup(name: str, color: str, stroke: float = 1.75) -> str:
    """Full SVG document for Lucide icon `name`, stroked in `color`.

    Lucide's default stroke is 2; 1.75 looks a little lighter and crisper at the
    16px size used in the HUD. Round caps and joins match the Lucide style.
    """
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
        f'stroke-linejoin="round">{LUCIDE_PATHS[name]}</svg>'
    )


def render(svg: str, size: int, dpr: float = 2.0) -> QPixmap:
    """Rasterise SVG markup into a `size` x `size` (logical pixels) transparent pixmap.

    `dpr` is the device pixel ratio. The default of 2.0 renders at double
    resolution so icons stay sharp on Retina displays, which is what most Macs have.
    """
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    # Allocate the pixmap in physical pixels (e.g. 32x32 for a 16px icon at 2x).
    px = QPixmap(int(size * dpr), int(size * dpr))
    # A new QPixmap's contents are uninitialised; clear it so only the glyph shows.
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # Scale the SVG's viewBox to fill the whole physical-pixel canvas.
    renderer.render(painter, QRectF(0, 0, size * dpr, size * dpr))
    painter.end()
    # Tell Qt the pixmap is high-DPI so it is drawn at `size` logical pixels, not 2x larger.
    px.setDevicePixelRatio(dpr)
    return px


def line_icon(name: str, color: str, size: int = 16) -> QIcon:
    """A QIcon of Lucide icon `name` in `color`, for buttons and labels."""
    return QIcon(render(svg_markup(name, color), size))


def star_mark(color: str, size: int = 18) -> QPixmap:
    """The app's star logo as a pixmap filled with `color` (the header uses accent gold)."""
    return render(STAR_SVG.format(c=color), size)


def app_icon_pixmap(size: int = 256) -> QPixmap:
    """Dock / app icon: gilt star on the slate night square (matches the HUD palette).

    Drawn in plain pixels (no device-pixel-ratio scaling) so the star stays centred when the
    PNG is handed to AppKit for the Dock.
    """
    from src.theme import colors

    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # Rounded square ground — a bare star on transparency disappears in the macOS Dock.
    painter.setBrush(QColor(colors.BG_MAIN))
    painter.setPen(Qt.PenStyle.NoPen)
    radius = size * 0.22
    painter.drawRoundedRect(0, 0, size, size, radius, radius)
    star_size = max(8, int(size * 0.55))
    star = render(STAR_SVG.format(c=colors.ACCENT_GOLD), star_size, dpr=1.0)
    painter.drawPixmap((size - star_size) // 2, (size - star_size) // 2, star)
    painter.end()
    return px


def app_icon() -> QIcon:
    """Multi-size QIcon for the application (window chrome and Dock when possible)."""
    icon = QIcon()
    for size in (16, 32, 64, 128, 256, 512):
        icon.addPixmap(app_icon_pixmap(size))
    return icon


def write_svg(name: str, color: str, path) -> str:
    """Write a line icon to disk for stylesheet `url()` use; returns the path.

    Qt stylesheets can only load images from files or resources, not from markup
    strings, so icons used in QSS (like the drop-down chevron) are cached to disk.
    The stroke is the full Lucide weight of 2.0 because these glyphs are drawn very
    small (around 12px) and a thinner line would look faint.
    """
    from pathlib import Path

    p = Path(path)
    # Create the cache folder on first use.
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(svg_markup(name, color, stroke=2.0))
    return str(p)
