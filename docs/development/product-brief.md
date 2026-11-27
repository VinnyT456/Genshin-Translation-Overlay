# Product

<!-- impeccable:product-schema 1 -->

## Platform

desktop (macOS and Windows, PyQt6 floating overlay)

## Users

Players of Genshin Impact learning Chinese while they play. The HUD uses one Guided layout, with settings to show or hide pinyin, translation, dictionary detail and grammar help.

## Product Purpose

Genshin Dialogue Translator reads in-game dialogue via screen capture + OCR and shows it in a compact HUD beside the game: the translated line above the game text, pinyin when the output is Chinese, plus vocabulary and sentence breakdowns for Chinese text. Success is the player understanding the line before the dialogue advances, without leaving the game.

## Positioning

Lives inside the play session: docked over a fixed dead zone of the Genshin window (below the top-right menu icons, left of the ping pill), scaled to the game window, fed live by OCR rather than pasted text.

## Operating Context

- Glanced at mid-dialogue, a second or two at a time, over a busy and colorful game scene.
- Window is roughly 580×286 at a 1342×867 game window; it must not cover the game's own UI.
- Mouse use only, quick; click-through/lock mode lets it sit passive.

## Capabilities and Constraints

- Done: demo data, Guided learning controls, settings, dictionary popup, OCR → live dialogue, game-language choice with per-language OCR models, English↔Chinese offline translation (Marian / CTranslate2 and llama.cpp), word breakdown, vocabulary journal with cloze flashcards, multilingual local speech, and click-to-hear word pronunciation.
- Not yet built: Japanese furigana and a fully reliable Genshin terminology dictionary (some names can be mistranslated). Do not show UI that implies these work.
- Must keep in the dock: speaker name (+ pinyin when output is Chinese), Dialogue / Vocabulary / Breakdown tabs, app name/mark.
- Primary glance target: the Chinese line with per-word pinyin.

## Brand Commitments

- Name: Genshin Dialogue Translator.
- Genshin-themed, but not a copy of Genshin's UI or HoYoverse assets.
- Modern, not fully macOS-imitative; must not feel generic or AI-generated.

## Product Principles

1. The dialogue line is the hero; everything else is quieter.
2. Never fight the game: small footprint, no covering game UI, readable over any scene.
3. Guided by default — the learner can switch reading aids and study detail on or off without changing HUD modes.
4. Nothing too small to read at a glance, nothing so big it crowds the line.
