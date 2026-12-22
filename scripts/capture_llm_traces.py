"""Run LLM idea extraction over the sample posts and save one trace per post.

Review the result with trace-review (github.com/forbiddenlink/trace-review):

    ANTHROPIC_API_KEY=... uv run python scripts/capture_llm_traces.py -o traces.jsonl
    trace-review serve traces.jsonl

Each post is one claude-haiku-5-5 call. The 100 sample posts cost about $0.10.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from packages.core import nlp  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    p.add_argument(
        "-o", "--out", type=Path, required=True, help="traces file to append to"
    )
    p.add_argument("--posts", type=Path, default=ROOT / "data" / "sample_posts.json")
    p.add_argument("-n", type=int, default=100, help="how many posts to run")
    a = p.parse_args()
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("error: ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    os.environ["USE_LLM_EXTRACTION"] = "true"
    os.environ["LLM_TRACE_FILE"] = str(a.out)
    posts = json.loads(a.posts.read_text())[: a.n]
    before = len(a.out.read_text().splitlines()) if a.out.exists() else 0
    for i, post in enumerate(posts, 1):
        text = f"{post.get('title', '')}\n\n{post.get('content', '')}".strip()
        ideas = nlp.extract_ideas_llm(text)
        print(f"{i}/{len(posts)}: {len(ideas)} ideas", file=sys.stderr)
    after = len(a.out.read_text().splitlines()) if a.out.exists() else 0
    print(f"wrote {after - before} traces to {a.out}")
    return 0 if after > before else 1


if __name__ == "__main__":
    sys.exit(main())
