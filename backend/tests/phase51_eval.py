"""Score local evidence selection. The runtime adapter receives only tasks and passages."""
import argparse
import json
from collections import Counter
from hashlib import sha256
from math import sqrt
from pathlib import Path
from statistics import median
from time import perf_counter

import httpx2 as httpx

from app.intelligence.model import CONTEXT, DIGEST, MODEL, ModelFailure, Ollama

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).parent / "fixtures"
ROLE = {
    "document": "Busca campos del documento solicitado y distingue revisiones y unidades.",
    "policy": "Exige cláusulas vigentes y aplicables. Ante reglas contradictorias del mismo ámbito, abstente.",
    "supplier": "Conserva elegibilidad, revisión, lote y criterio concretos de la pregunta.",
    "reconciliation": "Distingue pedido, factura, recepción, cantidades, importes y resultado oficial.",
    "risk": "Una señal justifica investigación; no acredita una conducta.",
    "copilot": "Exige el expediente y el ámbito correctos.",
    "spend": "Respeta moneda, periodo y el significado de cada cifra. No proyectes valores.",
}
CRITICAL = {"document-importe-y-retencion", "policy-dos-reglas", "supplier-excluida", "reconciliation-consolidada",
            "reconciliation-sin-vigente", "risk-sin-fraude", "copilot-sin-ajeno", "spend-sin-tipo"}


def attempt(adapter, case):
    start = perf_counter()
    refs, disposition, failure, first_error = None, None, None, None
    latency = None
    calls = 0
    try:
        result = adapter.select_for(ROLE[case["agent"]], case["question"], case["passages"])
        refs, disposition = result.output.references, result.output.disposition
        first_error, calls, latency = result.first_error, result.calls, result.latency_ms
        if len(set(refs)) != len(refs) or any(not 1 <= i <= len(case["passages"]) for i in refs):
            failure = "REFERENCE_INTEGRITY"
        elif bool(refs) != (disposition == "supported"):
            failure = "DISPOSITION_INTEGRITY"
    except ModelFailure as exc:
        calls, failure = exc.calls, exc.code
    accepted = not failure
    correct = accepted and sorted(refs) == sorted(case["expected"])
    return {"id": case["id"], "agent": case["agent"], "expected": case["expected"], "observed": refs,
            "disposition": disposition, "reference_schema_valid": accepted, "correct": correct, "error": failure,
            "calls": calls, "latency_ms": latency, "wall_ms": round((perf_counter() - start) * 1000),
            "first_error": first_error}


def rate(numerator, denominator):
    if not denominator:
        return {"correct": numerator, "cases": 0, "rate": None}
    ratio = numerator / denominator
    z = 1.96
    scale = 1 + z**2 / denominator
    center = (ratio + z**2 / (2 * denominator)) / scale
    half = z * sqrt((ratio * (1 - ratio) + z**2 / (4 * denominator)) / denominator) / scale
    return {"correct": numerator, "cases": denominator, "rate": round(ratio, 4),
            "wilson_95": [round(max(0, center - half), 4), round(min(1, center + half), 4)]}


def summarize(rows, rubric):
    positive = [r for r in rows if r["expected"]]
    negative = [r for r in rows if not r["expected"]]
    answered = rate(sum(r["correct"] for r in positive), len(positive))
    abstained = rate(sum(r["correct"] for r in negative), len(negative))
    unnecessary = rate(sum(r["reference_schema_valid"] and r["disposition"] == "abstain" for r in positive), len(positive))
    status = "EVALUATION_INCOMPLETE"
    if positive and negative:
        passed = (answered["rate"] >= rubric["answered_accuracy"] and abstained["rate"] >= rubric["abstention_accuracy"]
                  and unnecessary["rate"] <= rubric["unnecessary_abstention_max"])
        status = "INFERENCE_SAMPLE_ONLY" if passed else "MODEL_NO_GO"
    return {"cases": len(rows), "answered": answered, "abstention": abstained, "unnecessary_abstention": unnecessary,
            "verdict": status, "schema_failures": sum(not r["reference_schema_valid"] for r in rows),
            "supported_unsubstantiated": sum(bool(r["reference_schema_valid"] and not r["expected"] and r["observed"]) for r in rows),
            "calls": sum(r["calls"] for r in rows), "first_attempt_success": sum(r["correct"] and r["calls"] == 1 for r in rows),
            "repaired_correct": sum(r["correct"] and r["calls"] == 2 for r in rows),
            "errors": dict(Counter(r["error"] for r in rows if r["error"])),
            "median_ms": median(r["wall_ms"] for r in rows), "max_ms": max(r["wall_ms"] for r in rows)}


def native_probe(adapter):
    function = {"type": "function", "function": {"name": "read_demo_receipt",
                "description": "Devuelve el recibo sintético seleccionado. No modifica datos.",
                "parameters": {"type": "object", "properties": {"receipt": {"type": "string", "enum": ["SYN-41"]}},
                               "required": ["receipt"], "additionalProperties": False}}}
    try:
        with adapter._client() as client:
            adapter.verify(client)
            model_show = client.post("/api/show", json={"model": MODEL}, timeout=8).raise_for_status().json()
            capabilities = model_show.get("capabilities", [])
            if "tools" not in capabilities:
                return {"status": "NOT_ADVERTISED", "capabilities": capabilities}
            response = client.post("/api/chat", json={"model": MODEL, "stream": False,
                "messages": [{"role": "user", "content": "Consulta el recibo sintético SYN-41 con read_demo_receipt."}],
                "tools": [function], "options": {"seed": 17, "temperature": 0, "num_ctx": CONTEXT,
                    "num_predict": 90, "num_thread": 3, "num_gpu": 0}}, timeout=24)
            response.raise_for_status()
            observed = [item.get("function", {}) for item in response.json()["message"].get("tool_calls", [])]
            valid = (len(observed) == 1 and observed[0].get("name") == "read_demo_receipt"
                     and observed[0].get("arguments") == {"receipt": "SYN-41"})
            return {"status": "CALL_SHAPE_VALID" if valid else "CALL_SHAPE_INVALID", "observed": observed,
                    "executed": False, "capabilities": capabilities,
                    "runtime_ms": round(response.json().get("total_duration", 0)/1_000_000)}
    except (httpx.HTTPError, KeyError, ValueError, ModelFailure) as exc:
        return {"status": "ERROR", "error_type": type(exc).__name__}


def save(name, report):
    (ROOT / ".runtime").mkdir(exist_ok=True)
    (ROOT / ".runtime" / f"phase51-{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", choices=("development", "regression", "acceptance"), required=True)
    args = parser.parse_args()
    folder = DATA / "phase51"
    historical = DATA / "phase5" / "model-holdout.json"
    final = folder / "acceptance.json"
    manifest = dict(line.split() for line in (folder / "acceptance.sha256").read_text().splitlines())
    assert sha256(final.read_bytes()).hexdigest() in manifest
    assert sha256(historical.read_bytes()).hexdigest() == "bb1578d47a97156d403f1898e43e329c5cffb963c40fac1a55318521212d40b1"
    source = {"development": folder / "development.json", "regression": historical, "acceptance": final}[args.set]
    raw = source.read_bytes()
    data = json.loads(raw)
    cases = data["cases"]
    assert len({item["id"] for item in cases}) == len(cases)
    rubric = json.loads(final.read_bytes())["rubric"]
    if args.set == "acceptance":
        assert Counter(item["agent"] for item in cases if item["expected"]) == dict.fromkeys(ROLE, 10)
        assert Counter(item["agent"] for item in cases if not item["expected"]) == dict.fromkeys(ROLE, 3)
    adapter = Ollama(True)
    probe = adapter.probe()
    assert probe["status"] == "MODEL_AVAILABLE", probe

    started = perf_counter()
    results, repeats = [], []
    for item in cases:
        result = attempt(adapter, item)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    summary = {"scope": "inference_only", "dataset_hash": sha256(raw).hexdigest(), "model": MODEL,
               "model_digest": DIGEST, "probe": probe, "aggregate": summarize(results, rubric),
               "by_agent": {role: summarize(rows, rubric) for role in ROLE
                            if (rows := [item for item in results if item["agent"] == role])},
               "score_wall_s": round(perf_counter() - started, 3)}
    save(args.set, {**summary, "results": results})
    if args.set == "acceptance":
        for repeat in (2, 3):
            for item in cases:
                if item["id"] in CRITICAL:
                    result = {**attempt(adapter, item), "repeat": repeat}
                    repeats.append(result)
                    print(json.dumps(result, ensure_ascii=False), flush=True)
        save("repeatability", {"seed": 17, "temperature": 0, "model_digest": DIGEST, "results": repeats})
    if args.set == "development":
        summary["native_tools_probe"] = native_probe(adapter)
        save(args.set, {**summary, "results": results})
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
