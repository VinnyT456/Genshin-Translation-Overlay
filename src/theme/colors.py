"""Teyvat night palette: slate-indigo ground, parchment text, gilt accent.

Every colour in the app comes from here. Values are strings ready to drop into a Qt
stylesheet: "#RRGGBB" hex, or "rgba(r, g, b, a)" with a 0..1 alpha for translucent ones.

The accent-related names (ACCENT_GOLD, ACCENT_GOLD_MUTED, HAIRLINE_GOLD, FILL_SELECTED and
CATEGORY_COLORS["game_term"]) are reassigned at runtime by `apply_accent` in
src/theme/accents.py when the user picks another accent; the values below are only the
gilt defaults. Read them as `colors.ACCENT_GOLD` when styling, so you get the current value.
"""

# --- backgrounds, darkest to lightest ---
BG_MAIN = "#141A26"  # window ground; the HUD panel paints this same colour (20, 26, 38) with alpha
BG_ELEVATED = "#1C2433"  # cards and popups that float above the ground
BG_SECONDARY = "#232C3D"  # inputs, the selected tab segment

# --- accent (default "gilt"; see the module docstring) ---
ACCENT_GOLD = "#D9B97A"
ACCENT_GOLD_MUTED = "#A88F5E"

# --- text, most to least prominent ---
TEXT_PRIMARY = "#ECE5D8"  # warm parchment instead of pure white, easier on the eyes over the game
TEXT_SECONDARY = "#AEB4C2"
TEXT_FAINT = "#868EA0"  # placeholders, idle states
TEXT_PINYIN = "#C6CAD4"  # between primary and secondary: readable but quieter than the hanzi
SUCCESS_GREEN = "#8FC1A0"
BORDER = "#3A4356"

# --- translucent overlays ---
# Built from TEXT_PRIMARY (236, 229, 216) or the accent (217, 185, 122) at low alpha, so they
# lighten whatever is underneath instead of covering it with a flat colour.
HAIRLINE = "rgba(236, 229, 216, 0.08)"  # dividers
HAIRLINE_GOLD = "rgba(217, 185, 122, 0.30)"  # accent borders on cards and popups
FILL_SUBTLE = "rgba(236, 229, 216, 0.06)"  # resting background of quiet buttons
FILL_HOVER = "rgba(236, 229, 216, 0.11)"  # the same, under the mouse
FILL_SELECTED = "rgba(217, 185, 122, 0.16)"  # selected list rows, checked icon buttons

# Text colour for each word category (keys are `VocabCategory` values from
# src/models/dialogue.py). Used to colour hanzi and their underlines in the dialogue line.
# Note: this is a dict, so `apply_accent` edits it in place; the entries that reference
# constants above captured the default values at import time.
CATEGORY_COLORS = {
    "ordinary": TEXT_PRIMARY,
    "character": "#E6CFA3",
    "location": "#8FB3DA",
    "item": "#D4B483",
    "weapon": "#C9A0A0",
    "element": SUCCESS_GREEN,
    "game_term": ACCENT_GOLD,
}

# Pinyin colour per Mandarin tone, used when "tone colouring" is on
# (`PronunciationToken.tone_color`). "5" is the neutral tone.
TONE_COLORS = {
    "1": "#8FB3DA",  # steady, level pitch
    "2": SUCCESS_GREEN,  # rising pitch
    "3": "#D9B97A",  # dipping then lifting pitch
    "4": "#D4A0A0",
    "5": TEXT_FAINT,
}
