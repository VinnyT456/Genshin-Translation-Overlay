"""Look and feel: colour palette, fonts, accent colours and Qt stylesheets.

Modules:
    colors          the palette (module-level constants, some re-pointed at runtime)
    accents         the user-selectable accent colours and `apply_accent`
    fonts           font stacks, including the user-selectable dialogue font
    apply           `apply_theme`: pushes appearance / language settings into the above
    global_style    app-wide stylesheet, set once on the QApplication in src/app.py
    hud_style       stylesheet for the floating HUD, plus per-label text styles
    settings_style  stylesheet for the settings window

Widgets should read theme values as `colors.X` / `fonts.X` at styling time (not
`from src.theme.colors import X` at import time), because accent and font settings replace
those module attributes while the app runs.
"""
