"""Spot common grammar patterns in a Chinese sentence, to explain why it means what it does.

This is a small rule list, not a parser: each rule is a regular expression plus a short note
for learners. It only recognises the patterns that matter most for beginners, and it lists the
sentence-shaping ones (because...so, 把, 被) before the small particles (了, 的, 吗).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.models.dialogue import GrammarPattern

# At most this many notes are shown for one line, so the Breakdown tab stays readable.
MAX_NOTES = 4


@dataclass(frozen=True)
class Rule:
    regex: re.Pattern
    pattern: str  # how the pattern is written for learners
    meaning: str
    explanation: str
    example: str


def rule(regex: str, pattern: str, meaning: str, explanation: str, example: str) -> Rule:
    return Rule(re.compile(regex), pattern, meaning, explanation, example)


# Ordered by importance: the first MAX_NOTES that match are shown.
RULES = [
    rule(r"因为.+所以", "因为…所以…", "because … so …",
         "Gives a reason and its result. Chinese usually says both halves; English only one.",
         "因为下雨，所以我没去。"),
    rule(r"虽然.+(但是|但|可是|却)", "虽然…但是…", "although … but …",
         "Chinese pairs the two words, where English uses only one of 'although' and 'but'.",
         "虽然很累，但是很开心。"),
    rule(r"如果.+(就|的话)", "如果…就…", "if … then …",
         "如果 starts the condition; 就 introduces what follows from it.",
         "如果你想去，我就陪你。"),
    rule(r"不但.+而且", "不但…而且…", "not only … but also …",
         "Adds a second, stronger point to the first.",
         "他不但聪明，而且很努力。"),
    rule(r"一边.+一边", "一边…一边…", "… while …",
         "Two actions happening at the same time.",
         "她一边走一边唱歌。"),
    rule(r"越来越", "越来越…", "more and more …",
         "Describes something steadily increasing.",
         "天气越来越冷了。"),
    rule(r"把[^，。！？]+", "把 + object + verb", "do something TO the object",
         "把 moves the object in front of the verb to stress what happens to it. The verb needs a result, not just the bare verb.",
         "请把门关上。"),
    rule(r"被", "被 (passive)", "is done by someone",
         "The receiver comes first, then 被, then the doer (which may be left out).",
         "我的钱包被偷了。"),
    rule(r"是[^，。！？]+的[。！？~～]*$", "是…的", "it is … that …",
         "Puts the focus on how, when or where something happened, once it is known that it happened.",
         "我是昨天来的。"),
    rule(r"比", "A 比 B + adjective", "A is more … than B",
         "比 compares two things. The adjective stays plain: no 'more' or '-er'.",
         "今天比昨天冷。"),
    rule(r"(正在|正)[^，。！？]", "正在 + verb", "currently doing",
         "Marks an action in progress, like '-ing'.",
         "他正在吃饭。"),
    rule(r"(去|吃|见|看|来|做|听|说|到|玩)过", "verb + 过", "have done before",
         "过 after a verb says you have had that experience.",
         "我去过蒙德。"),
    rule(r"(已经|已)[^，。！？]*了", "已经…了", "already",
         "已经 and 了 together say something is already done.",
         "他已经走了。"),
    rule(r"(让|叫|请)[^，。！？]", "让 + person + verb", "let / make / ask someone to",
         "让, 叫 and 请 are followed by who does the action, then the action.",
         "请让我看看。"),
    rule(r"(想|要)[^，。！？]", "想 / 要 + verb", "want to / going to",
         "想 is 'would like to'; 要 is stronger ('want to', 'will').",
         "我想去看看。"),
    rule(r"(可以|能|会)[^，。！？]", "可以 / 能 / 会 + verb", "can / may / know how to",
         "可以 is permission, 能 is ability or possibility, 会 is a learned skill or a likely event.",
         "你可以进来。"),
    rule(r"(没有|没)[^，。！？]", "没(有) + verb", "did not / have not",
         "没 negates the past or 'has/have'. Use 不 for habits and the future.",
         "我没看见他。"),
    rule(r"吗", "…吗？", "yes/no question",
         "Add 吗 to the end of a statement to turn it into a yes/no question.",
         "你是旅行者吗？"),
    rule(r"呢", "…呢？", "and what about …? / still",
         "Asks 'what about …?' or softens a question; also marks something still going on.",
         "你呢？"),
    rule(r"吧", "…吧", "suggestion / probably",
         "Softens a request into a suggestion, or guesses 'probably'.",
         "我们走吧。"),
    rule(r"了", "了", "completed action / new situation",
         "After a verb, 了 marks it as completed. At the end of a sentence, it marks a change ('now it is …').",
         "我吃了饭。"),
    rule(r"的", "…的…", "'s / descriptive link",
         "的 links a describing word or phrase to the noun it describes, and shows possession.",
         "我的朋友。"),
]


def find_grammar(sentence: str) -> list[GrammarPattern]:
    """The grammar notes that apply to `sentence`, most important first."""
    notes: list[GrammarPattern] = []
    for entry in RULES:
        if entry.regex.search(sentence):
            notes.append(
                GrammarPattern(
                    pattern=entry.pattern,
                    meaning=entry.meaning,
                    explanation=entry.explanation,
                    examples=[entry.example],
                )
            )
            if len(notes) == MAX_NOTES:
                break
    return notes
