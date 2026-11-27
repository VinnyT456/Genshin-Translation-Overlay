"""Opus-MT pair routes and the unused-pair cleanup."""

from pathlib import Path

from src.services.translation.pairs import (
    HF_MODELS,
    ROUTES,
    forget_unused,
    route_for,
    supported_languages,
    write_usage,
)


def test_english_is_a_single_hop_into_chinese():
    assert route_for("en") == ("en-zh",)


def test_japanese_pivots_through_english():
    assert route_for("ja") == ("ja-en", "en-zh")


def test_german_uses_the_direct_pair():
    assert route_for("de") == ("de-zh",)


def test_unknown_language_has_no_route():
    assert route_for("xx") == ()
    assert route_for("zh-Hans") == ()  # Chinese never goes through Opus-MT


def test_every_route_hop_has_a_hugging_face_model():
    for language, hops in ROUTES.items():
        for hop in hops:
            assert hop in HF_MODELS, f"{language} needs {hop} in HF_MODELS"


def test_supported_languages_cover_the_routes_and_chinese():
    assert {"zh-Hans", "zh-Hant"} <= supported_languages()
    assert set(ROUTES) <= supported_languages()


def test_forget_unused_deletes_only_stale_known_pairs(tmp_path):
    root = tmp_path / "opus-mt"
    usage_path = root / "usage.json"
    now = 1_700_000_000.0
    day = 86400

    def fake_pair(name: str) -> Path:
        folder = root / name
        folder.mkdir(parents=True)
        (folder / "model.bin").write_bytes(b"x")
        return folder

    fresh = fake_pair("en-zh")
    stale = fake_pair("ja-en")
    unknown = fake_pair("not-a-real-pair")  # not in HF_MODELS: leave alone
    write_usage(
        {
            "en-zh": now - 5 * day,  # used 5 days ago → keep
            "ja-en": now - 40 * day,  # used 40 days ago → delete
        },
        usage_path,
    )

    removed = forget_unused(root, usage_path, unused_after_days=30, now=now)

    assert removed == ["ja-en"]
    assert fresh.is_dir() and not stale.exists() and unknown.is_dir()
    # usage.json no longer lists the deleted pair
    assert "ja-en" not in usage_path.read_text()
    assert "en-zh" in usage_path.read_text()


def test_forget_unused_uses_folder_mtime_when_usage_is_missing(tmp_path):
    root = tmp_path / "opus-mt"
    usage_path = root / "usage.json"
    now = 1_700_000_000.0
    pair = root / "en-zh"
    pair.mkdir(parents=True)
    (pair / "model.bin").write_bytes(b"x")
    # No usage.json entry: mtime decides. Make the folder look old.
    old = now - 60 * 86400
    import os

    os.utime(pair, (old, old))

    removed = forget_unused(root, usage_path, unused_after_days=30, now=now)

    assert removed == ["en-zh"]
    assert not pair.exists()
