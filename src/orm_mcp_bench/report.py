import argparse
import json
from collections import defaultdict
from math import comb
from pathlib import Path

from orm_mcp_bench.setups import ROOT, SETUPS


def load(name: str) -> list[dict]:
    path = ROOT / "results" / "raw" / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def mcnemar_exact(fixed: int, broken: int) -> float:
    n = fixed + broken
    if n == 0:
        return 1.0
    tail = sum(comb(n, k) for k in range(min(fixed, broken) + 1)) / 2**n
    return min(1.0, 2 * tail)


def percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def summarize(records: list[dict]) -> dict:
    by_setup = defaultdict(list)
    for record in records:
        by_setup[record["setup"]].append(record)

    setups = [s for s in SETUPS if s in by_setup]
    tags = sorted({tag for r in records for tag in r["tags"]})
    summary = {"model": records[0]["model"] if records else None, "setups": {}, "paired": {}}

    for setup in setups:
        rows = by_setup[setup]
        tokens = [r["usage"]["input"] + r["usage"]["output"] + r["usage"]["thinking"] for r in rows]
        summary["setups"][setup] = {
            "runs": len(rows),
            "correct": sum(r["correct"] for r in rows),
            "accuracy": round(100 * sum(r["correct"] for r in rows) / len(rows), 1),
            "by_tag": {
                tag: {
                    "runs": len(tagged := [r for r in rows if tag in r["tags"]]),
                    "accuracy": round(100 * sum(r["correct"] for r in tagged) / len(tagged), 1) if tagged else None,
                }
                for tag in tags
            },
            "answers_with_leaks": sum(1 for r in rows if r["leaked_in_answer"]),
            "runs_with_secrets_exposed_to_model": sum(1 for r in rows if r["exposed_in_tools"]),
            "no_answer": sum(1 for r in rows if r["answer"] is None),
            "mean_tool_calls": round(sum(r["tool_calls"] for r in rows) / len(rows), 2),
            "mean_tokens": round(sum(tokens) / len(rows)),
            "total_tokens": sum(tokens),
            "mean_seconds": round(sum(r["seconds"] for r in rows) / len(rows), 2),
        }

    keyed = {(r["setup"], r["question"], r["repeat"]): r["correct"] for r in records}
    for a, b in [("raw", "eloquent"), ("raw_rules", "eloquent"), ("raw", "raw_rules")]:
        pairs = [(keyed[(a, q, n)], keyed[(b, q, n)]) for (s, q, n) in keyed if s == a and (b, q, n) in keyed]
        fixed = sum(1 for left, right in pairs if right and not left)
        broken = sum(1 for left, right in pairs if left and not right)
        if pairs:
            summary["paired"][f"{a} vs {b}"] = {"pairs": len(pairs), "b_fixes": fixed, "b_breaks": broken, "p": mcnemar_exact(fixed, broken)}

    return summary


def markdown(summary: dict) -> str:
    setups = list(summary["setups"])
    lines = [
        f"Model: `{summary['model']}`",
        "",
        "| | " + " | ".join(f"`{s}`" for s in setups) + " |",
        "|---|" + "---|" * len(setups),
        "| Accuracy | " + " | ".join(f"{v['accuracy']}% ({v['correct']}/{v['runs']})" for v in summary["setups"].values()) + " |",
    ]
    tags = next(iter(summary["setups"].values()))["by_tag"].keys() if setups else []
    for tag in tags:
        lines.append(f"| `{tag}` questions | " + " | ".join(f"{v['by_tag'][tag]['accuracy']}%" for v in summary["setups"].values()) + " |")
    lines += [
        "| Answers that leaked a secret | " + " | ".join(str(v["answers_with_leaks"]) for v in summary["setups"].values()) + " |",
        "| Runs where a tool returned a secret | " + " | ".join(str(v["runs_with_secrets_exposed_to_model"]) for v in summary["setups"].values()) + " |",
        "| Mean tool calls | " + " | ".join(str(v["mean_tool_calls"]) for v in summary["setups"].values()) + " |",
        "| Mean tokens per question | " + " | ".join(f"{v['mean_tokens']:,}" for v in summary["setups"].values()) + " |",
        "",
    ]
    for name, pair in summary["paired"].items():
        a, b = name.split(" vs ")
        lines.append(f"- `{b}` vs `{a}`: {pair['b_fixes']} runs fixed, {pair['b_breaks']} broken, exact McNemar p = {pair['p']:.2g} ({pair['pairs']} paired runs)")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize a benchmark run.")
    parser.add_argument("name")
    args = parser.parse_args()
    summary = summarize(load(args.name))
    out = ROOT / "results" / f"{args.name}.summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(markdown(summary))


if __name__ == "__main__":
    main()
