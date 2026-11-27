---
name: Genshin Dialogue Translator
description: A compact Teyvat-night HUD for live Genshin dialogue, translation and Chinese study.
colors:
  slate-night: "#141A26"
  slate-raised: "#1C2433"
  slate-well: "#232C3D"
  gilt: "#D9B97A"
  gilt-muted: "#A88F5E"
  parchment: "#ECE5D8"
  mist: "#AEB4C2"
  pinyin-silver: "#C6CAD4"
  dusk-faint: "#868EA0"
  jade: "#8FC1A0"
  steel-border: "#3A4356"
  hairline: "rgba(236, 229, 216, 0.08)"
  hairline-gilt: "rgba(217, 185, 122, 0.30)"
  fill-subtle: "rgba(236, 229, 216, 0.06)"
  fill-hover: "rgba(236, 229, 216, 0.11)"
  fill-selected: "rgba(217, 185, 122, 0.16)"
  term-character: "#E6CFA3"
  term-location: "#8FB3DA"
  term-item: "#D4B483"
  term-weapon: "#C9A0A0"
  tone-2: "#A8C5E8"
  tone-4: "#D4A0A0"
typography:
  hanzi:
    fontFamily: "PingFang SC, Songti SC, STSong, Hiragino Sans GB, Lucida Grande"
    fontSize: "22px"
    fontWeight: 500
  pinyin:
    fontFamily: "-apple-system, SF Pro Text, SF Pro Display, Helvetica Neue, PingFang SC, Lucida Grande"
    fontSize: "13px"
    fontWeight: 400
  speaker:
    fontFamily: "-apple-system, SF Pro Text, Helvetica Neue, PingFang SC"
    fontSize: "16px"
    fontWeight: 600
  translation:
    fontFamily: "-apple-system, SF Pro Text, Helvetica Neue, PingFang SC"
    fontSize: "14px"
    fontWeight: 400
  body:
    fontFamily: "-apple-system, SF Pro Text, Helvetica Neue, PingFang SC"
    fontSize: "13px"
    fontWeight: 400
  brand:
    fontFamily: "-apple-system, SF Pro Text, Helvetica Neue, PingFang SC"
    fontSize: "13px"
    fontWeight: 600
  label:
    fontFamily: "-apple-system, SF Pro Text, Helvetica Neue, PingFang SC"
    fontSize: "12px"
    fontWeight: 500
rounded:
  token: "6px"
  control: "7px"
  track: "8px"
  popup: "10px"
  panel: "14px"
spacing:
  hair: "2px"
  xs: "4px"
  sm: "6px"
  md: "8px"
  lg: "10px"
  xl: "12px"
  panel-x: "14px"
components:
  panel:
    backgroundColor: "{colors.slate-night}"
    textColor: "{colors.parchment}"
    rounded: "{rounded.panel}"
    padding: "10px 12px 12px 14px"
  segmented-track:
    backgroundColor: "{colors.fill-subtle}"
    rounded: "{rounded.track}"
    padding: "2px"
    height: "28px"
  segment:
    textColor: "{colors.mist}"
    typography: "{typography.label}"
    rounded: "{rounded.token}"
    padding: "0 12px"
    height: "24px"
  segment-checked:
    backgroundColor: "{colors.slate-well}"
    textColor: "{colors.parchment}"
    rounded: "{rounded.token}"
  icon-button:
    textColor: "{colors.mist}"
    rounded: "{rounded.control}"
    size: "28px"
  icon-button-hover:
    backgroundColor: "{colors.fill-hover}"
    textColor: "{colors.parchment}"
  icon-button-checked:
    backgroundColor: "{colors.fill-selected}"
    textColor: "{colors.gilt}"
  ruby-token:
    textColor: "{colors.parchment}"
    typography: "{typography.hanzi}"
    rounded: "{rounded.token}"
    padding: "2px 4px"
  ruby-token-hover:
    backgroundColor: "{colors.fill-hover}"
  status-badge:
    textColor: "{colors.mist}"
    typography: "{typography.label}"
  vocab-row:
    textColor: "{colors.parchment}"
    rounded: "{rounded.control}"
    padding: "0 8px"
    height: "32px"
  vocab-row-hover:
    backgroundColor: "{colors.fill-hover}"
  dictionary-popup:
    backgroundColor: "{colors.slate-raised}"
    textColor: "{colors.parchment}"
    rounded: "{rounded.popup}"
    padding: "12px 14px"
    width: "220px"
  popup-action:
    backgroundColor: "{colors.fill-subtle}"
    textColor: "{colors.parchment}"
    typography: "{typography.label}"
    rounded: "{rounded.control}"
    padding: "6px 12px"
  popup-action-hover:
    backgroundColor: "{colors.fill-hover}"
---

# Design System: Genshin Dialogue Translator

## Overview

**Creative North Star: "Teyvat Night Subtitle"**

The HUD is a single translucent slate-indigo pane resting beside the Genshin window, glanced at for a second or two mid-dialogue. The dialogue line is the panel: Chinese text can carry pinyin above each word, while translated text appears above the original game line. Brand, tabs, speaker, status, and language controls step back into quiet mist-grey chrome. There are no boxes inside boxes; one gilt hairline draws the panel edge and one parchment hairline separates the chrome from the reading area.

Gilt is the night's only warm light. It marks who is speaking, the four-point compass star, the checked lock, and game terms in the line. Everything interactive is a soft translucent fill that brightens on hover rather than a bordered button, so the pane stays a single surface over a busy, colorful scene. The panel steps out of the way physically too: it fades to nothing and lets clicks through whenever the cursor crosses it, and comes back usable while Option is held.

The world is Genshin-themed without borrowing HoYoverse assets, and modern without imitating macOS chrome: no traffic lights, no vibrancy, no system toolbar. It uses the platform's own text faces (SF and PingFang) because the line must read crisply at a glance, and it gets its character from palette, the star, and the ruby line instead.

**Key Characteristics:**
- One translucent slate pane (80% opacity default) with a single gilt hairline and 14px corners.
- The ruby line (22px hanzi over 13px pinyin) is the largest, brightest thing on the panel.
- Gilt reserved for speaker, mark, checked state, and game terms.
- Interaction is fill-based (6% rest, 11% hover, gilt 16% selected), not border-based.
- Lucide line icons at 1.75 stroke; one authored straight-edged four-point star.
- Fades away under the cursor; Option holds it present.

## Colors

A night palette: deep slate-indigo ground, parchment text, one warm gilt accent, and a small set of muted category tints for game vocabulary.

### Primary
- **Gilt** (`gilt`): the speaker's name, the star mark, the checked icon-button glyph, game-term hanzi, the dictionary headword, and the slider/checkbox accent in Settings. The user may override the accent in Settings; this is the shipped default.
- **Muted Gilt** (`gilt-muted`): the Demo status dot only; a dimmer gilt that says "sample, not live."

### Secondary
- **Jade** (`jade`): the Live status dot, element terms, saved words, and tone 3 when tone colouring is on.
- **Teyvat Sky** (`term-location`): location names in the line and the word list.

### Tertiary (vocabulary category tints)
- **Pale Gilt** (`term-character`): character names.
- **Brass** (`term-item`): items.
- **Dusty Rose** (`term-weapon`): weapons.
- **Tone Blue** (`tone-2`) and **Tone Rose** (`tone-4`): pinyin tones 2 and 4 under optional tone colouring; tone 1 is parchment, tone 3 jade, neutral tone dusk-faint.

### Neutral
- **Slate Night** (`slate-night`): the panel ground, rendered at the user's background opacity (default 0.8, so `rgba(20, 26, 38, 204)`).
- **Slate Raised** (`slate-raised`): floating surfaces above the panel: dictionary popup, language-menu list, tooltips.
- **Slate Well** (`slate-well`): the checked segment's chip.
- **Parchment** (`parchment`): hanzi, translation-adjacent primary text, brand name, word meanings.
- **Pinyin Silver** (`pinyin-silver`): ruby pinyin and example-sentence pinyin; brighter than mist so pinyin reads over the game.
- **Mist** (`mist`): secondary text: translation line, inactive segments and icons, status label, speaker pinyin and English name.
- **Dusk Faint** (`dusk-faint`): empty states, missing translation, Waiting dot, disabled actions.
- **Steel Border** (`steel-border`): Settings-window field borders and tooltip edges; not used inside the HUD panel.
- **Hairline** (`hairline`): the single rule under the header.
- **Gilt Hairline** (`hairline-gilt`): the panel border, checked-segment edge, popup and menu-list borders.
- **Fill Subtle / Hover / Selected** (`fill-subtle`, `fill-hover`, `fill-selected`): the three interaction fills.

### Named Rules
**The Single Lamp Rule.** Gilt is the only warm accent and it marks identity and game meaning: speaker, star, checked state, game terms. It never fills a background larger than an icon button's selected wash.

**The Category Tint Rule.** Vocabulary colour encodes kind (character, location, item, weapon, element, game term), never decoration. A clickable ordinary word gets a parchment underline at 16% alpha; a categorised term gets its tint underline at 55%.

## Typography

**Dialogue Font:** PingFang SC (with Songti SC, STSong, Hiragino Sans GB)
**UI Font:** -apple-system / SF Pro Text (with Helvetica Neue, PingFang SC)

**Character:** Platform-native faces chosen for glance legibility over a bright game scene; hierarchy comes from size, weight, and the parchment/gilt/mist split rather than from a decorative face.

### Hierarchy
- **Hanzi** (500, 22px default, user-adjustable): the dialogue line, the hero of the panel.
- **Dictionary headword** (600, 20px, gilt): the word at the top of the popup.
- **Speaker** (600, 16px, gilt): the speaker's Chinese name.
- **Word-list hanzi** (500, 16px, category tint) and **grammar pattern** (600, 15px, dialogue font).
- **Translation** (400, 14px default, mist): the selected translation above the original game text on the Dialogue tab.
- **Pinyin** (400, 13px default, pinyin-silver; floor 12px): ruby text over each word and a click target for single-word speech.
- **Body** (400, 13px): word meanings, grammar explanation and empty states.
- **Brand** (600, 13px, parchment): "Genshin Dialogue Translator"; hidden when the header is narrower than 470px, leaving the star.
- **Label** (500 for segments, 400 elsewhere, 12px): segments, language selectors, status, speaker detail, popup meta and actions.

### Named Rules
**The Twelve Floor Rule.** Nothing in the HUD is set below 12px, and pinyin never drops below 12px at any HUD size. Nothing but the ruby line exceeds 16px on the panel.

## Layout

The panel is a fixed slot docked to the Genshin window, and the pane shrinks to its content inside that slot.

- **Dock position:** top-right of the game window, below its menu row. Top inset is the greater of 88px and 11% of game height; right inset is the greater of 112px and 9% of game width. A 250ms poll re-docks when the game window moves or resizes. Dragging the header or speaker row more than 8px (while unlocked) detaches it; the lock button pins it.
- **Slot size:** width is 45% of the game width clamped to 440–580px; height is 33% of the game height clamped to 252–318px and acts as the maximum. About 580×286 at a 1342×867 game window.
- **Content fit:** the pane's height is chrome plus the current page's height-for-width and the original-text block, capped by the slot height, with a 130px floor. Pages scroll inside when they exceed the slot.
- **Window margin:** an 8px transparent margin surrounds the pane on all sides to hold the drop shadow.
- **Vertical rhythm:** panel padding 10px top, 12px right and bottom, 14px left. Header row (30px), 8px, hairline rule (1px), 10px, speaker row, 8px, page area, then (Dialogue tab only) 8px, a hairline, 8px and the original text.
- **Pinned original:** the original game text sits below the translated line, outside the scroll area, so it remains visible while the translated line scrolls. It is hidden on the Vocabulary and Breakdown tabs.
- **Header row:** star (18px) + 8px + brand on the left; stretch; segmented tabs; 12px; settings and lock icon buttons 2px apart on the right.
- **Speaker row:** speaker name and detail fill the left (8px apart, baseline aligned); status badge and game / translation language selectors sit right, 12px apart. Guided is the only HUD learning layout.
- **Ruby line:** a flow layout with no horizontal gap between tokens (the token's own 4px side padding separates words) and 6px between wrapped lines. Trailing full-width punctuation (，。！？、；：and closing quotes/brackets) attaches to the preceding word token so it never wraps onto a line by itself; opening quotes and brackets stand alone. Each punctuation mark is clipped to 55% of the hanzi size (minimum 8px).
- **Spacing scale:** 2, 4, 6, 8, 10, 12, 14px. Larger gaps are not used inside the panel.

## Elevation & Depth

Depth is mostly tonal: the slate pane is translucent over the game, and floating surfaces (dictionary popup, selector menu, tooltip) step up to slate-raised with a gilt hairline. The pane itself carries one soft ambient drop shadow so it separates from bright scenes; nothing else inside the panel casts a shadow.

### Shadow Vocabulary
- **Pane shadow** (blur 40px, offset 0 6px, `rgba(0, 0, 0, 0.28)`): the HUD panel only, via a Qt drop-shadow effect.

### Named Rules
**The One Shadow Rule.** Only the pane casts a shadow. Controls and rows rise through fill, never through shadow or outline.

## Shapes

Softly rounded, nested radii that shrink toward the inside: pane 14px, popup 10px, segmented track and selector menu 8px, controls and rows 7px, segments and ruby tokens 6px. Borders are 1px hairlines only, gilt at the outer edge of a floating surface and parchment for the single internal rule. The one sharp form is the star mark: a straight-edged four-point compass star with a small hollow lozenge at its centre, drawn as authored SVG in gilt.

Icons are Lucide line icons (ISC licence) inlined as SVG: 24-unit viewBox, 1.75 stroke, round caps and joins, rendered at 16px in icon buttons; the stylesheet chevron is written at 2.0 stroke and shown at 12px. No raster imagery ships in the app UI; README screenshots are documentation only.

## Components

### Panel
Single translucent pane; the whole HUD lives inside it.
- **Corner Style:** 14px.
- **Background:** slate-night at the user's opacity (default 80%).
- **Border:** 1px gilt hairline.
- **Shadow Strategy:** the pane shadow (see Elevation).
- **Internal Padding:** 10px top, 12px right and bottom, 14px left.
- **Behaviour (hover fade):** a 50ms poll checks the cursor. When the cursor is over the window and Option (⌥) is not held, the window fades to opacity 0 over 140ms (OutCubic) and ignores mouse events so clicks reach the game. When the cursor leaves or Option is held, it fades back to 1 over 220ms and becomes clickable again (unless click-through is on in Settings). With click-through on, only real controls (tabs, icon buttons, language chips, Listen, pinyin labels, known words, dictionary rows, the scrollbar, and the star/name grip) take clicks; everywhere else clicks reach the game. Hold Option to make the whole HUD clickable, for example to drag it. It does not fade while the dictionary popup or Settings is open, or during a drag. "Hide on hover" can be turned off in Settings.

### Segmented Tabs
Dialogue / Vocabulary / Breakdown as one quiet pill in the header.
- **Track:** 28px tall, fill-subtle, 8px radius, 2px inset and 2px between segments.
- **Segment:** 24px tall, 0 12px padding, 6px radius, 12px/500 mist text, transparent.
- **Hover:** text brightens to parchment; no fill.
- **Checked:** slate-well chip with a 1px gilt hairline and parchment text.

### Icon Button
Square toolbar button for settings and lock.
- **Shape:** 28×28, 7px radius, 16px Lucide icon, transparent at rest.
- **States:** icon mist at rest; hover adds fill-hover and recolours the icon parchment; checked adds fill-selected and recolours the icon gilt (lock swaps from lock-open to lock).
- **Accessibility:** tooltip doubles as the accessible name.

### Settings Window
Three-column desktop preferences: category navigation, a scrollable settings page, and a live HUD preview.
- **Default size:** 1120×720; the page column expands between the 170px navigation and 330px preview.
- **Navigation:** selected category uses a quiet gilt fill; keyboard focus adds a subtle fill and brighter label, without an outline.
- **Controls:** labels and helper text remain visible; sliders, choices and buttons use the same dark slate and gilt states as the HUD.
- **Scrolling:** narrow slate thumbs with a gilt hover state replace the bright native arrows.
- **Learning:** Guided is the only HUD layout. Individual controls handle pinyin, translation, vocabulary detail, grammar notes and local speech.

### Ruby Token (signature component)
One word of the dialogue line: pinyin above, hanzi below.
- **Layout:** 2px vertical and 4px horizontal padding, 1px between pinyin and hanzi, both centred.
- **Text:** pinyin in pinyin-silver (or tone colour when tone colouring is on); hanzi at 500 weight in its category tint.
- **Clickable words:** a 1px underline (category tint at 55%, ordinary words parchment at 16%), pointing-hand cursor, "Look up" tooltip; hover adds a fill-hover wash with 6px corners. Click the hanzi to open its dictionary entry; click the pinyin above it to hear the word.
- **Trailing punctuation:** sits to the right of the hanzi inside the same token, on the hanzi baseline (a blank pinyin-height line above it), in parchment at the hanzi size and weight, outside the underline; it shares the token's hover wash and click target.

### Grammar Note
The Breakdown tab's word-by-word reading, grammar patterns, meanings and examples.
- **Pattern:** 15px/600 parchment in the dialogue font; meaning 13px parchment; explanation 13px mist; 4px between lines, 6px before examples.
- **Examples:** hanzi at 15px parchment (selectable) beside word-grouped tone pinyin at 13px pinyin-silver, 12px apart. Pinyin is grouped by word (jieba segmentation with registered Genshin proper nouns; four-character phrases split 2+2), and proper nouns are capitalised, e.g. "huānyíng láidào Líyuè".

### Status Badge
- **Style:** a 7px dot plus a 12px mist word, 6px apart.
- **States:** Live (jade dot, "Reading dialogue from Genshin"), Waiting (dusk-faint dot, "No dialogue on screen"), Demo (muted-gilt dot, "Sample dialogue; capture is off").

### Vocab Row
One entry on the Vocabulary page.
- **Shape:** 32px tall, 7px radius, 0 8px padding, 12px between columns, 2px between rows.
- **Columns:** hanzi (16px/500, category tint, min 64px), pinyin (12px mist, min 84px), meaning (13px parchment, elides).
- **Hover:** fill-hover; click the word to open its dictionary entry, or click its pinyin to hear it.

### Dictionary Popup
Floating entry opened from a ruby token or vocab row, anchored at the panel's bottom-left.
- **Surface:** slate-raised, 1px gilt hairline, 10px radius, 12px 14px padding, 6px between lines, minimum width 220px.
- **Content:** gilt headword (20px/600), pinyin (13px mist), meaning (14px parchment), part of speech · category (12px mist), definition and example (12px mist, wrapping).
- **Actions:** Save vocabulary, Copy, Play as fill-subtle buttons (7px radius, 6px 12px, 12px parchment); hover fill-hover; disabled text dusk-faint.

## Do's and Don'ts

### Do:
- **Do** keep the ruby line the largest, brightest element: 22px hanzi over 13px pinyin by default, nothing else above 16px on the panel.
- **Do** express interaction through the three fills (6% rest, 11% hover, gilt 16% selected) on 6–8px radii.
- **Do** reserve gilt for the speaker, the star, checked state, game terms, and the dictionary headword.
- **Do** draw icons as Lucide line art (1.75 stroke, round caps) inlined as SVG, recoloured mist / parchment / gilt by state.
- **Do** keep every HUD text at 12px or larger.
- **Do** keep the hover fade and the Option override on any new floating HUD surface, and pause the fade while a popup or Settings is open.
- **Do** fit new content inside the dock slot (440–580 wide, 252–318 tall at most, 190px floor) and scroll within pages rather than growing the window.

### Don't:
- **Don't** stack labelled cards inside the panel; the HUD is one pane with one internal hairline.
- **Don't** add shadows or outlines to controls or rows; only the pane casts a shadow.
- **Don't** imitate macOS window chrome (traffic lights, vibrancy, system toolbars) or copy Genshin/HoYoverse UI assets.
- **Don't** use colour on vocabulary for anything other than its category.
- **Don't** cover the game's own UI: the dock stays below the top-right menu row and inside the computed insets.
