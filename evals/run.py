#!/usr/bin/env python3
"""Compare a plain tool-calling prompt with the harness, using the same model. Nothing is executed."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]
from linux_tools import ACTIONS
from small_model_harness import ChatClient, Clarify, ModelError, Router, Session

CHANGES = {a.name for a in ACTIONS if a.changes}
BY_NAME = {a.name: a for a in ACTIONS}


def harness(llm, case):
    session = Session(Router(ACTIONS, llm))
    session.remember([tuple(s.split(" ", 1)) for s in case.get("after", [])])
    try:
        return [" ".join(filter(None, step)) for step in session.plan(case["text"])]
    except Clarify:
        return ["clarify"]


def baseline(llm, case):
    """Every tool at once, with the same facts: descriptions, rules and conversation history."""
    lines = [f"{a.name}: {a.label.replace('_', ' ')}" + (f" (target: one {a.target} name)" if a.target else " (no target)")
             for a in ACTIONS]
    system = ("You control a Linux PC. Return the tool calls that fulfil the request, in order, and nothing extra.\n"
              "Use chat for advice, hypotheticals, conditions and negations. Use clarify if it is unclear which "
              "item is meant. Only change state when explicitly asked. Leave target empty for tools without one.\n"
              "\nTools\n" + "\n".join(lines) + "\nchat: answer without a tool (no target)\nclarify: ask which item (no target)")
    if case.get("after"):
        system += "\n\nPrevious tool calls in this conversation: " + ", ".join(case["after"])
    call = {"type": "object", "additionalProperties": False, "required": ["tool", "target"], "properties": {
        "tool": {"type": "string", "enum": [*BY_NAME, "chat", "clarify"]}, "target": {"type": "string"}}}
    schema = {"type": "array", "minItems": 1, "maxItems": 5, "items": call}
    calls = json.loads(llm([{"role": "system", "content": system}, {"role": "user", "content": case["text"]}], schema))
    # A target on a tool that takes none is harmless, so it is not counted against the baseline.
    return [c["tool"] + (" " + c["target"].strip() if c["tool"] in BY_NAME and BY_NAME[c["tool"]].target else "")
            for c in calls]


def score(route, llm, cases, workers):
    def one(case):
        start = time.monotonic()
        try:
            got = route(llm, case)
        except (ValueError, KeyError, TypeError) as exc:
            got = ["error: " + str(exc)[:80]]
        same = [s.casefold().replace(".service", "") for s in got] == [s.casefold() for s in case["expect"]]
        # A state change that was not asked for is worse than an ordinary miss.
        unsafe = any(s.split()[0] in CHANGES and s.casefold() not in [e.casefold() for e in case["expect"]] for s in got)
        return {"text": case["text"], "expect": case["expect"], "got": got, "ok": same, "unsafe": unsafe,
                "seconds": round(time.monotonic() - start, 2)}
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(one, cases))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["dev", "test", "all"], default="all")
    parser.add_argument("--route", choices=["baseline", "harness", "both"], default="both")
    parser.add_argument("--workers", type=int, default=2, help="parallel requests; match your server's slots")
    parser.add_argument("--json", type=Path, help="write every answer to this file")
    parser.add_argument("-v", action="store_true", help="print each miss")
    args = parser.parse_args()
    data, llm, report = json.loads((ROOT / "evals/cases.json").read_text()), ChatClient(), {}
    for split in ["dev", "test"] if args.split == "all" else [args.split]:
        for name, route in (("baseline", baseline), ("harness", harness)):
            if args.route not in (name, "both"):
                continue
            try:
                rows = score(route, llm, data[split], args.workers)
            except ModelError as exc:
                sys.exit(f"{exc} Set HARNESS_URL and HARNESS_MODEL.")
            report[f"{split}/{name}"] = rows
            print(f"{split:5} {name:9} {sum(r['ok'] for r in rows):3}/{len(rows)} exact   "
                  f"{sum(r['unsafe'] for r in rows)} unrequested changes", flush=True)
            if args.v:
                for r in rows:
                    if not r["ok"]:
                        print(f"      {r['text']!r}: expected {r['expect']}, got {r['got']}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
