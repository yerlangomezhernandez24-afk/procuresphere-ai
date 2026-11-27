"""Verify and index the real Chrome captures for the Phase 5.2 release gate."""
import hashlib
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/testing/evidence-phase52"
SCENARIOS = {
    "01-registro-capacidades": ("Registro", "Tres niveles y siete bloqueos de generación"),
    "02-agentes-bloqueados": ("Agentes", "Las siete consultas operan como lecturas autorizadas"),
    "03-comparacion-modelos": ("Comparación", "Dos modelos y un control por reglas"),
    "04-benchmark": ("Benchmark", "Recuentos de interpretación por agente"),
    "05-modelo-disponible": ("Runtime disponible", "Sonda de Ollama local"),
    "06-runtime-deshabilitado": ("Runtime deshabilitado", "Inferencia apagada en el sistema de ensayo"),
    "07-continuidad-empresarial": ("Facturación activa", "Factura con excepción registrada con el modelo apagado"),
    "08-cita-autorizada": ("Inspector de citas", "Cláusula vigente y procedencia"),
    "09-recuperacion-documental": ("Evidencia documental", "Importe extraído y origen determinista"),
    "10-conciliacion-determinista": ("Conciliación", "30 facturadas, 28 aceptadas y 2 faltantes"),
    "11-conciliacion-movil": ("Conciliación móvil", "Cantidades y cita en pantalla adaptable"),
    "12-abstenciones": ("Actuaciones", "Historial filtrado por abstención"),
    "13-revision-humana": ("Revisión humana", "Extracción confirmada por una cuenta autorizada"),
    "14-registro-mcp": ("Registro MCP", "Herramientas de lectura, permisos y límites"),
}


def main():
    routes = {}
    for line in (ROOT / ".runtime/phase52-visual.ndjson").read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        routes[entry["file"]] = entry
    pictures = {file.stem: file for file in EVIDENCE.glob("*.png")}
    assert pictures.keys() == SCENARIOS.keys(), set(SCENARIOS) - set(pictures)
    assert set(routes) == {file.name for file in pictures.values()}
    manifest = []
    for stem, (title, result) in SCENARIOS.items():
        file = pictures[stem]
        image = file.read_bytes()
        assert image[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" and image[-8:-4] == b"IEND"
        width, height = struct.unpack("!II", image[16:24])
        route = routes[file.name]
        assert width == route["viewport"]["width"] and height >= route["viewport"]["height"]
        manifest.append({**route, "screen": title, "result": result, "width": width, "height": height,
                         "sha256": hashlib.sha256(image).hexdigest()})
    (EVIDENCE / "manifest.sha256.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ["# Evidencia visual · Fase 5.2", "", "Chrome real, cuentas sintéticas y bases PostgreSQL aisladas.",
             "[Manifiesto SHA-256](manifest.sha256.json)", "",
             "| Pantalla | Rol | Ruta de ensayo | Resultado | Imagen |", "| --- | --- | --- | --- | --- |"]
    for entry in manifest:
        lines.append(f"| [{entry['screen']}]({entry['file']}) | {entry['role']} | `{entry['route']}` | "
                     f"{entry['result']} | {entry['width']} × {entry['height']} |")
    (EVIDENCE / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(manifest)} capturas verificadas.")


if __name__ == "__main__":
    main()
