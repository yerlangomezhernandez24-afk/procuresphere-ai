"""Register held-out measurements using the trusted PostgreSQL migration role."""
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]


def main():
    frozen = (ROOT / "backend/tests/fixtures/phase5/model-holdout.json").read_bytes()
    expected = {item["id"]: item for item in json.loads(frozen)["cases"]}
    report = json.loads((ROOT / ".runtime/phase5-inference.json").read_text(encoding="utf-8"))
    assert report["dataset_hash"] == hashlib.sha256(frozen).hexdigest()
    assert report["model"] == "qwen2.5:1.5b"
    assert report["model_digest"] == "65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b"
    assert len(report["results"]) == len(expected) and {item["id"] for item in report["results"]} == expected.keys()
    scores = defaultdict(list)
    for item in report["results"]:
        oracle = expected[item["id"]]
        assert item["agent"] == oracle["agent"] and item["expected"] == oracle["expected"]
        indexes = item["observed"]
        scores[item["agent"]].append(bool(item["reference_schema_valid"] and isinstance(indexes, list)
                                         and sorted(indexes) == sorted(oracle["expected"])))
    url = make_url(os.environ["PROCURE_EVAL_OWNER_URL"])
    if url.host != "127.0.0.1" or not ((url.database or "").startswith(("procuresphere_e2e_", "procuresphere_test_"))
                                     or url.database == "procuresphere"):
        raise SystemExit("La evaluación requiere una base local del proyecto.")
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as db:
            organization = db.execute(text("SELECT id FROM organizations WHERE slug=:slug"),
                                      {"slug": os.environ.get("PROCURE_EVAL_ORG", "northstar")}).scalar_one()
            for agent, values in scores.items():
                count, correct = len(values), sum(values)
                verdict = "GO_LIMITED" if count >= 3 and correct/count >= 0.90 else "NO_GO"
                metrics = {"correct": correct, "cases": count, "scope": "Selección sintética de evidencia",
                           "global_abstention": report["abstention"], "median_ms": report["median_ms"]}
                db.execute(text("""INSERT INTO ai_evaluations(org_id,id,model,model_digest,agent,dataset_hash,verdict,metrics)
                    VALUES(:org,:id,:model,:digest,:agent,:dataset,:verdict,CAST(:metrics AS jsonb))
                    ON CONFLICT(org_id,model_digest,agent,dataset_hash) DO NOTHING"""),
                           {"org": organization, "id": uuid4(), "model": report["model"], "digest": report["model_digest"],
                            "agent": agent, "dataset": report["dataset_hash"], "verdict": verdict,
                            "metrics": json.dumps(metrics)})
    finally:
        engine.dispose()
    print(f"Evaluación de {len(scores)} agentes registrada en PostgreSQL local.")


if __name__ == "__main__":
    main()
