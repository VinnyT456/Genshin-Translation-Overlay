"""Accent colours: the default gilt plus one per Genshin element.

The user picks one in Settings > Appearance (swatches built from `ACCENTS` in
src/ui/settings/pages/appearance.py). `apply_theme` (src/theme/apply.py) then calls
`apply_accent`, which rewrites the accent-derived entries of `src.theme.colors` so every
widget that restyles itself afterwards uses the new colour.
"""

from __future__ import annotations

from src.theme import colors

# key -> (label, hex)
# The key is what is stored in settings; the label is shown in the settings window.
# Element colours are picked to evoke the in-game element icons while staying readable on
# the dark slate background.
ACCENTS: dict[str, tuple[str, str]] = {
    "gilt": ("Gilt", "#D9B97A"),
    "anemo": ("Anemo", "#7FD1B9"),
    "geo": ("Geo", "#E3A94A"),
    "electro": ("Electro", "#B993E8"),
    "dendro": ("Dendro", "#A5CB5A"),
    "hydro": ("Hydro", "#5FA8F0"),
    "pyro": ("Pyro", "#EF7E5F"),
    "cryo": ("Cryo", "#9FDCEB"),
}


def rgb(hex_color: str) -> tuple[int, int, int]:
    """Parse "#RRGGBB" (the "#" is optional) into an (r, g, b) tuple of 0..255 ints.

    Raises ValueError / IndexError for malformed input; `apply_accent` relies on that.
    """
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def apply_accent(hex_color: str) -> None:
    """Re-point every accent-derived colour; widgets read `colors.*` when they style."""
    # A broken value in the settings file falls back to the default gilt instead of crashing.
    try:
        r, g, b = rgb(hex_color)
    except (ValueError, IndexError):
        r, g, b = rgb(ACCENTS["gilt"][1])
        hex_color = ACCENTS["gilt"][1]
    colors.ACCENT_GOLD = hex_color
    # Muted accent: 68% accent mixed with 32% of the main background (#141A26 = 20, 26, 38),
    # i.e. the accent as if seen through a dark veil. Used for "needs attention" states that
    # should not shout. (For gilt this gives #99865F, a touch darker than the static default
    # in colors.py, which is overwritten here at startup anyway.)
    colors.ACCENT_GOLD_MUTED = "#{:02X}{:02X}{:02X}".format(
        int(r * 0.68 + 20 * 0.32), int(g * 0.68 + 26 * 0.32), int(b * 0.68 + 38 * 0.32)
    )
    # Translucent versions of the accent: a 30% hairline for borders and a 16% fill for
    # selected items, so they tint the background rather than cover it.
    colors.HAIRLINE_GOLD = f"rgba({r}, {g}, {b}, 0.30)"
    colors.FILL_SELECTED = f"rgba({r}, {g}, {b}, 0.16)"
    # The dict is shared (pronunciation_token imports it directly), so mutate it in place
    # rather than replacing it; game terms are always drawn in the accent colour.
    colors.CATEGORY_COLORS["game_term"] = hex_color
