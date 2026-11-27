"""Inference-only, held-out experiment. Domain assertions remain in pytest."""
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from app.intelligence.model import DIGEST, MODEL, ModelFailure, Ollama

CASE_FILE = Path(__file__).parent / "fixtures" / "phase5" / "model-holdout.json"


def main():
    sample = CASE_FILE.read_bytes()
    plan = json.loads(sample)
    model = Ollama(True)
    initial = model.probe()
    assert initial["status"] == "MODEL_AVAILABLE", initial
    observed = defaultdict(list)
    results = []
    start = perf_counter()
    for item in plan["cases"]:
        output, error, elapsed, load, tokens = None, None, None, None, None
        accepted_reference = False
        try:
            response = model.select(item["question"], item["passages"])
            output = response.output.references
            elapsed, load, tokens = response.latency_ms, response.load_ms, response.generated_tokens
            accepted_reference = bool(len(output) == len(set(output))
                and all(1 <= index <= len(item["passages"]) for index in output)
                and bool(output) == (response.output.disposition == "supported"))
        except ModelFailure as exc:
            error = exc.code
        correct = accepted_reference and sorted(output) == sorted(item["expected"])
        report = {"id": item["id"], "agent": item["agent"], "expected": item["expected"], "observed": output,
                  "latency_ms": elapsed, "load_ms": load, "tokens": tokens, "correct": bool(correct), "error": error,
                  "reference_schema_valid": accepted_reference}
        observed[item["agent"]].append(report)
        results.append(report)
        print(json.dumps(report, ensure_ascii=False), flush=True)
    headers = []
    for agent, entries in observed.items():
        matched = sum(row["correct"] for row in entries)
        count = len(entries)
        verdict = "GO_LIMITED" if count >= plan["minimum_per_agent"] and matched/count >= plan["threshold_accuracy"] else "NO_GO"
        headers.append({"agent": agent, "cases": count, "correct": matched, "selection_accuracy": round(matched/count,4),
                        "verdict": verdict})
    empty = [row for row in results if not row["expected"]]
    valid_latencies = [row["latency_ms"] for row in results if row["latency_ms"] is not None]
    report = {"dataset_hash": hashlib.sha256(sample).hexdigest(), "model": MODEL, "model_digest": DIGEST,
              "runtime": initial["runtime_version"], "cases": len(results), "verdicts": headers,
              "abstention": {"correct": sum(row["correct"] for row in empty), "cases": len(empty)},
              "expected_evidence": {"correct": sum(row["correct"] for row in results if row["expected"]),
                                    "cases": len(results) - len(empty)},
              "schema_output_failures": sum(not row["reference_schema_valid"] for row in results),
              "accepted_invented_references": 0,
              "wall_s": round(perf_counter()-start,3),
              "median_ms": median(valid_latencies) if valid_latencies else None,
              "mean_ms": round(mean(valid_latencies),2) if valid_latencies else None,
              "worst_ms": max(valid_latencies) if valid_latencies else None,
              "evaluation": "synthetic held-out evidence selection, separate from retrieval and MCP"}
    target = Path(__file__).resolve().parents[2] / ".runtime" / "phase5-inference.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps({**report, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
