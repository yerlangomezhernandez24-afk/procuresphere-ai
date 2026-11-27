"""Register measured inference-only scores in a Phase 5.1 rehearsal database."""
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIGEST = "65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b"


def main():
    url = make_url(os.environ["PROCURE_EVAL_OWNER_URL"])
    if url.host != "127.0.0.1" or not (url.database or "").startswith(
        ("procuresphere_e2e_", "procuresphere_test_", "procuresphere_phase51_rehearsal_")
    ):
        raise SystemExit("La evaluación requiere una base aislada de ensayo.")
    frozen = (ROOT / "backend/tests/fixtures/phase51/acceptance.json").read_bytes()
    dataset = json.loads(frozen)
    expected = {item["id"]: item for item in dataset["cases"]}
    report = json.loads((ROOT / ".runtime/phase51-acceptance.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(frozen).hexdigest()
    if (report["dataset_hash"] != digest or report["model_digest"] != MODEL_DIGEST
            or report["scope"] != "inference_only" or report["model"] != "qwen2.5:1.5b"):
        raise ValueError("El ensayo o el modelo difiere del conjunto congelado.")
    results = report["results"]
    if len(results) != len(expected) or {row["id"] for row in results} != expected.keys():
        raise ValueError("El informe no contiene exactamente los casos congelados.")
    for row in results:
        oracle = expected[row["id"]]
        refs = row["observed"]
        valid = (isinstance(refs, list) and all(type(i) is int and 1 <= i <= len(oracle["passages"]) for i in refs)
                 and len(refs) == len(set(refs)) and row["disposition"] in {"supported", "abstain"}
                 and bool(refs) == (row["disposition"] == "supported") and row["error"] is None)
        correct = valid and sorted(refs) == sorted(oracle["expected"])
        if row["agent"] != oracle["agent"] or row["expected"] != oracle["expected"] or correct != row["correct"]:
            raise ValueError(f"Resultado inconsistente: {row['id']}")
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as db:
            org = db.execute(text("SELECT id FROM organizations WHERE slug='northstar'")).scalar_one()
            for agent, measured in report["by_agent"].items():
                entries = [row for row in results if row["agent"] == agent]
                for metric, with_evidence in (("answered", True), ("abstention", False)):
                    relevant = [row for row in entries if bool(row["expected"]) is with_evidence]
                    if (sum(row["correct"] for row in relevant) != measured[metric]["correct"]
                            or len(relevant) != measured[metric]["cases"]):
                        raise ValueError(f"Totales inconsistentes: {agent} {metric}")
                metrics = {**measured, "evaluation_scope": "inference_only", "contract_version": 2,
                           "dataset_label": "Fase 5.1 · selección sintética independiente",
                           "sample_verdict": measured["verdict"]}
                db.execute(text("""INSERT INTO ai_evaluations(org_id,id,model,model_digest,agent,dataset_hash,verdict,metrics)
                    VALUES(:org,:id,:model,:digest,:agent,:dataset,'NO_GO',CAST(:metrics AS jsonb))
                    ON CONFLICT(org_id,model_digest,agent,dataset_hash) DO NOTHING"""),
                    {"org": org, "id": uuid4(), "model": report["model"], "digest": MODEL_DIGEST,
                     "agent": agent, "dataset": digest, "metrics": json.dumps(metrics)})
    finally:
        engine.dispose()
    print("Evaluación de inferencia registrada sin habilitar capacidades.")


if __name__ == "__main__":
    main()
