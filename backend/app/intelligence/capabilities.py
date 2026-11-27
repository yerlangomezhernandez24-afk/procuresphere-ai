"""Governance projections and server-side execution boundaries."""
import json
from pathlib import Path

from .contracts import Capability, ModelBenchmark
from .model import MODEL

GENERATION_BLOCKED = "GENERATIVE_NO_GO"
EVIDENCE_READY = "RETRIEVAL_AVAILABLE"
BENCHMARK_SUMMARY = Path(__file__).with_name("benchmark_phase52.json")


def registry(db, actor):
    from .agents import catalog

    actor.require("ai.use")
    measured = {row["agent"]: f'{row["model"]} · {row["correct"]}/{row["positive"]} exactas'
                for row in read_benchmark().agent_results if row["model"] == MODEL}
    capabilities = [
        Capability(id="enterprise", level="DETERMINISTIC", version=1, title="Operaciones empresariales",
                   dependencies=["postgresql", "domain"], state="DETERMINISTIC_AVAILABLE", evaluation="RELEASE_GATE",
                   scope="Permisos, reglas de negocio, ejecución de workflows y auditoría.", permissions=["ai.use"],
                   evidence="PHASE_5_2_ENTERPRISE_REGRESSION"),
    ]
    if actor.has("ap.read"):
        capabilities.append(Capability(
            id="financial_dossier", level="EVIDENCE", version=3, title="Expediente financiero",
            dependencies=["enterprise", "postgresql"], state=EVIDENCE_READY, evaluation="RELEASE_GATE",
            scope="Lectura de conciliaciones, documentos, recepciones y fuentes de la organización.",
            permissions=["ai.use", "ap.read"], evidence="PHASE_5_2_ENTERPRISE_REGRESSION",
        ))
    for agent in catalog(db, actor):
        capabilities.append(Capability(
            id=f"evidence.{agent.agent}", level="EVIDENCE", version=3, title=agent.title,
            dependencies=["enterprise", *agent.tools], state=EVIDENCE_READY, evaluation="RELEASE_GATE",
            scope="Evidencia de lectura autorizada según el recurso y el rol.", permissions=agent.permissions,
            evidence="PHASE_5_2_ENTERPRISE_REGRESSION",
        ))
        capabilities.append(Capability(
            id=f"generation.{agent.agent}", level="GENERATIVE", version=3, title=agent.title,
            dependencies=[f"evidence.{agent.agent}", "ollama"], state=GENERATION_BLOCKED,
            evaluation="AGENT_NO_GO", scope="Evaluación fuera del flujo empresarial.", permissions=["ai.operate"],
            blocked_reason="La generación operativa está bloqueada para esta versión.",
            evidence="PHASE_5_2_MODEL_BENCHMARK", model=MODEL, last_result=measured.get(agent.agent, agent.evaluation),
        ))
    if actor.has("ai.operate"):
        capabilities.append(Capability(
            id="lab", level="GENERATIVE", version=1, title="Laboratorio local", dependencies=["ollama", "synthetic"],
            state="GENERATIVE_EXPERIMENTAL", evaluation="SYNTHETIC_BENCHMARK", scope="Solo conjuntos sintéticos sellados.",
            permissions=["ai.operate"], evidence="PHASE_5_2_MODEL_BENCHMARK", model=MODEL,
        ))
    return capabilities


def benchmark(actor):
    actor.require("ai.operate")
    return read_benchmark()


def read_benchmark():
    try:
        return ModelBenchmark.model_validate(json.loads(BENCHMARK_SUMMARY.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return ModelBenchmark()


def isolated_proposal_fixture(service):
    database = service.engine.url.database or ""
    return service.engine.url.host == "127.0.0.1" and database.startswith(("procuresphere_test_", "procuresphere_e2e_"))
