"""Index and verify the screenshots produced by the Phase 5.1 Chrome rehearsal."""
import hashlib
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/testing/evidence-phase51"
SCENARIOS = {
    "01-siete-agentes": ("Estado de siete agentes", "Dictámenes registrados con generación bloqueada"),
    "02-comparacion": ("Comparación histórica y actual", "Denominadores independientes y estados por agente"),
    "03-metricas-por-agente": ("Métricas por agente", "Laboratorio, mediciones y SHA-256 del conjunto"),
    "04-inspector-citas": ("Inspector de citas", "Cláusula vigente y procedencia autorizada"),
    "05-abstencion": ("Abstención", "El preflight detectó ausencia de política"),
    "06-respuesta-validada": ("Selección válida", "Qwen real seleccionó la cita del caso aislado"),
    "07-respuesta-rechazada": ("Selección rechazada", "El doble omitió una cita financiera obligatoria"),
    "08-conciliacion-cantidades": ("Conciliación oficial", "30 facturadas, 28 aceptadas, 2 faltantes"),
    "09-registro-mcp": ("Herramientas MCP", "Registro de lectura con límites y permisos"),
    "10-propuesta-pendiente": ("Propuesta pendiente", "Caso de ensayo con doble, después de confirmar"),
    "11-propuesta-recuperada": ("Propuesta recuperada", "Misma propuesta tras terminar y reiniciar el worker de ensayo"),
    "12-runtime-disponible": ("Runtime disponible", "Ollama real y digest del modelo"),
    "13-runtime-deshabilitado": ("Runtime deshabilitado", "Contingencia con la bandera deshabilitada"),
    "14-continuidad-facturas": ("Continuidad empresarial", "Bandeja de facturas sin inferencia"),
    "15-tablet-evaluacion": ("Evaluación en tablet", "Comparación adaptable y detalle de métricas"),
    "16-movil-conciliacion": ("Conciliación en móvil", "Tabla local desplazable y cita de la diferencia"),
    "17-modelo-no-disponible": ("Modelo no disponible", "La comprobación recibe HTTP 503 de un servicio de ensayo aislado"),
}


def main():
    captures = ROOT / ".runtime/phase51-visual-routes.ndjson"
    routes = {}
    for line in captures.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        routes[item["file"]] = item
    pictures = {file.stem: file for file in EVIDENCE.glob("*.png")}
    assert pictures.keys() == SCENARIOS.keys(), set(SCENARIOS) - set(pictures)
    assert set(routes) == {file.name for file in pictures.values()}
    manifest = []
    for stem, (title, result) in SCENARIOS.items():
        file = pictures[stem]
        content = file.read_bytes()
        assert content[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" and content[-8:-4] == b"IEND", file
        width, height = struct.unpack("!II", content[16:24])
        state = routes[file.name]
        assert state["viewport"]["width"] == width and height >= state["viewport"]["height"], file
        manifest.append({**state, "screen": title, "result": result, "width": width, "height": height,
                         "sha256": hashlib.sha256(content).hexdigest()})
    (EVIDENCE / "manifest.sha256.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ["# Evidencia visual de Fase 5.1", "",
             ("Chrome real con PostgreSQL aislado y datos sintéticos. El fixture abrió un ámbito de prueba para la selección "
              "válida con Qwen y usó un doble para la omisión y la propuesta. Las evaluaciones registradas bloquean "
              "la generación de los siete agentes en el candidato."), "",
             "[Manifiesto SHA-256](manifest.sha256.json)", "",
             "| Pantalla | Rol | Ruta de ensayo | Resultado | Imagen |", "| --- | --- | --- | --- | --- |"]
    for item in manifest:
        lines.append(f"| [{item['screen']}]({item['file']}) | {item['role']} | `{item['route']}` | "
                     f"{item['result']} | {item['width']} × {item['height']} |")
    (EVIDENCE / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(manifest)} imágenes verificadas.")


if __name__ == "__main__":
    main()
