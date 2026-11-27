"""Measure the offline translation: speed, memory and a rough quality score.

    uv run python scripts/benchmark_translation.py                   # the default settings
    uv run python scripts/benchmark_translation.py --show            # also print every translation
    uv run python scripts/benchmark_translation.py --beam 1 --threads 4
    uv run python scripts/benchmark_translation.py --sweep           # beam 1/2/4 x threads 1/2/4
    uv run python scripts/benchmark_translation.py --languages en ja ru --categories short long

Needs the model from `scripts/prepare_translation_model.py`. Nothing here is estimated: every
number is measured on the machine that runs the script.

What is measured, per configuration:
    * model initialization time, and the memory it adds
    * the first translation after loading (cold start: includes one-time warm-up work)
    * the following translations (warm): mean, median and 95th percentile latency
    * a repeated translation answered from the cache
    * a quality proxy: overlap of characters with a Chinese reference sentence (chrF-style).
      It is only a rough guide: a correct translation can word things differently, and game
      names the model does not know score badly. Read the translations (--show) too.

In a sweep, each configuration runs in its own process, so every cold start and memory figure
is clean.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from translation_corpus import CORPUS, REFERENCES  # noqa: E402

from src.services.translation.config import TranslationConfig, model_problem  # noqa: E402

RESULT_MARKER = "BENCHMARK_RESULT "


def current_memory_mb() -> float:
    """Memory in use by this process right now (resident set size), in MB."""
    output = subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True)
    return int(output.stdout.strip() or 0) / 1024


def percentile(values: list[float], fraction: float) -> float:
    """The value below which `fraction` of the measurements fall (nearest-rank)."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(fraction * len(ordered) + 0.5) - 1))]


def char_ngrams(text: str, size: int) -> Counter:
    letters = [character for character in text if character.strip() and character.isalnum()]
    return Counter(tuple(letters[i : i + size]) for i in range(len(letters) - size + 1))


def quality(output: str, reference: str) -> float:
    """Character overlap between a translation and the reference, 0..1 (averaged over 1-3-grams)."""
    scores = []
    for size in (1, 2, 3):
        got, want = char_ngrams(output, size), char_ngrams(reference, size)
        overlap = sum((got & want).values())
        if not got or not want or not overlap:
            scores.append(0.0)
            continue
        precision, recall = overlap / sum(got.values()), overlap / sum(want.values())
        scores.append(2 * precision * recall / (precision + recall))
    return sum(scores) / len(scores)


def summarise(latencies_ms: list[float]) -> dict:
    return {
        "count": len(latencies_ms),
        "mean": statistics.fmean(latencies_ms),
        "median": statistics.median(latencies_ms),
        "p95": percentile(latencies_ms, 0.95),
    }


def run_one(beam: int, threads: int, languages: list[str], categories: list[str], repeats: int, device: str) -> dict:
    """Measure one configuration in this process."""
    from src.services.translation.service import TranslationService

    config = replace(TranslationConfig(), beam_size=beam, intra_threads=threads, device=device)
    items = [(language, category) for language in languages for category in categories]

    memory_before = current_memory_mb()
    started = time.perf_counter()
    service = TranslationService(config=config)
    init_seconds = time.perf_counter() - started
    memory_after = current_memory_mb()

    outputs: dict[tuple[str, str], str] = {}
    first_ms = 0.0
    warm: list[float] = []
    for round_number in range(repeats):
        for index, (language, category) in enumerate(items):
            service.cache.clear()  # measure the model, not the cache
            started = time.perf_counter()
            result = service.translate_detailed(CORPUS[language][category], language)
            elapsed = (time.perf_counter() - started) * 1000
            if result.error:
                raise SystemExit(f"translation failed for {language}/{category}: {result.error}")
            outputs[(language, category)] = result.text
            if round_number == 0 and index == 0:
                first_ms = elapsed  # the cold start: reported on its own, not in the warm figures
            else:
                warm.append(elapsed)

    # The same texts again, now answered from the cache.
    cached: list[float] = []
    for language, category in items:
        service.translate(CORPUS[language][category], language)  # fill the cache
    for language, category in items:
        started = time.perf_counter()
        result = service.translate_detailed(CORPUS[language][category], language)
        cached.append((time.perf_counter() - started) * 1000)
        assert result.cached, "expected a cache hit"

    scores = {key: quality(text, REFERENCES[key[1]]) for key, text in outputs.items()}
    return {
        "beam": beam,
        "threads": threads,
        "device": device,
        "init_seconds": init_seconds,
        "model_memory_mb": memory_after - memory_before,
        "process_memory_mb": current_memory_mb(),
        "first_ms": first_ms,
        "warm": summarise(warm) if warm else None,
        "cached": summarise(cached),
        "quality": statistics.fmean(scores.values()),
        "by_language": {
            language: statistics.fmean(scores[(language, category)] for category in categories)
            for language in languages
        },
        "outputs": [
            {"language": language, "category": category, "source": CORPUS[language][category],
             "translation": outputs[(language, category)], "score": scores[(language, category)]}
            for language, category in items
        ],
    }


def print_result(result: dict, show: bool) -> None:
    warm = result["warm"]
    print(f"\n=== beam {result['beam']}, {result['threads']} thread(s), {result['device']} ===")
    print(f"initialization        {result['init_seconds']:.2f} s   (+{result['model_memory_mb']:.0f} MB, process now {result['process_memory_mb']:.0f} MB)")
    print(f"first translation     {result['first_ms']:.0f} ms   (cold start)")
    if warm:
        print(
            f"warm translations     mean {warm['mean']:.0f} ms | median {warm['median']:.0f} ms | "
            f"p95 {warm['p95']:.0f} ms   (n={warm['count']})"
        )
    cached = result["cached"]
    print(f"cached translations   mean {cached['mean']:.3f} ms | p95 {cached['p95']:.3f} ms   (n={cached['count']})")
    print(f"quality (char overlap with reference, 0-1)   {result['quality']:.3f}")
    if len(result["by_language"]) > 1:
        print("  by language: " + "  ".join(f"{code} {score:.2f}" for code, score in result["by_language"].items()))
    if show:
        print("\nlanguage  category   score  source -> translation")
        for row in result["outputs"]:
            print(f"{row['language']:<9} {row['category']:<10} {row['score']:.2f}   {row['source']}\n{'':<31}-> {row['translation']}")


def run_sweep(args) -> None:
    """Run every beam x thread combination, each in a fresh process, and compare them."""
    results = []
    for beam in args.beams:
        for threads in args.thread_counts:
            command = [
                sys.executable, __file__, "--beam", str(beam), "--threads", str(threads),
                "--languages", *args.languages, "--categories", *args.categories,
                "--repeats", str(args.repeats), "--device", args.device, "--child",
            ]
            print(f"running beam={beam} threads={threads} ...", flush=True)
            completed = subprocess.run(command, capture_output=True, text=True)
            line = next((l for l in completed.stdout.splitlines() if l.startswith(RESULT_MARKER)), None)
            if line is None:
                print(f"  failed:\n{completed.stderr[-800:]}")
                continue
            results.append(json.loads(line[len(RESULT_MARKER):]))

    print("\nbeam threads  init(s)  cold(ms)  warm mean  median   p95   cached(ms)  model MB  quality")
    for r in results:
        w = r["warm"] or {"mean": float("nan"), "median": float("nan"), "p95": float("nan")}
        print(
            f"{r['beam']:>4} {r['threads']:>7} {r['init_seconds']:>8.2f} {r['first_ms']:>9.0f} "
            f"{w['mean']:>10.0f} {w['median']:>7.0f} {w['p95']:>6.0f} {r['cached']['mean']:>12.3f} "
            f"{r['model_memory_mb']:>9.0f} {r['quality']:>8.3f}"
        )
    if args.show and results:
        # Translations differ between beam widths, so show each beam's output once.
        for beam in args.beams:
            first = next((r for r in results if r["beam"] == beam), None)
            if first:
                print_result(first, show=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark the offline translation model.")
    parser.add_argument("--languages", nargs="+", default=list(CORPUS), choices=list(CORPUS))
    parser.add_argument("--categories", nargs="+", default=list(REFERENCES), choices=list(REFERENCES))
    parser.add_argument("--beam", type=int, default=2, help="beam size (default 2)")
    parser.add_argument("--threads", type=int, default=2, help="CPU threads (default 2)")
    parser.add_argument("--repeats", type=int, default=1, help="times to run the whole corpus (default 1)")
    parser.add_argument("--device", default="cpu", help="cpu (default) or mps")
    parser.add_argument("--show", action="store_true", help="print each source text and its translation")
    parser.add_argument("--sweep", action="store_true", help="compare beam sizes and thread counts")
    parser.add_argument("--beams", type=int, nargs="+", default=[1, 2, 4], help="beam sizes for --sweep")
    parser.add_argument("--thread-counts", type=int, nargs="+", default=[1, 2, 4], help="thread counts for --sweep")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)  # used by --sweep
    args = parser.parse_args()

    problem = model_problem()
    if problem:
        print(f"{problem}\nPrepare it with: uv run python scripts/prepare_translation_model.py", file=sys.stderr)
        return 1

    if args.sweep:
        run_sweep(args)
        return 0

    result = run_one(args.beam, args.threads, args.languages, args.categories, args.repeats, args.device)
    if args.child:
        print(RESULT_MARKER + json.dumps(result), flush=True)
    else:
        print_result(result, args.show)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
