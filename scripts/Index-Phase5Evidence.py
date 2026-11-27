import hashlib
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/testing/evidence-phase5"
LABELS = [
    ("Catálogo de agentes", "Modelo local disponible"),
    ("Política publicada", "Revisión sintética visible"),
    ("Cita vigente", "Pasaje autorizado y hash"),
    ("Consulta asistida", "Formulario de política"),
    ("Respuesta validada", "Inferencia observada con una cita válida en ensayo"),
    ("Procedencia documental", "Original, método y validación de total"),
    ("Extracción revisada", "Confirmación humana persistida"),
    ("Conciliación con evidencia", "Salida inválida y evidencia determinista de dos unidades"),
    ("Herramientas de lectura", "Registro MCP según rol"),
    ("Salud del runtime", "Runtime Ollama, modelo y digest"),
    ("Evaluación · tablet", "Estados de evaluación en interfaz adaptable"),
    ("Catálogo · móvil", "Vista móvil y navegación por teclado"),
    ("Modelo deshabilitado", "Contingencia con facturación disponible"),
]


def main():
    route_file = ROOT / ".runtime/phase5-evidence-routes.ndjson"
    routes = {record["file"]: record for entry in route_file.read_text(encoding="utf-8").splitlines()
              if entry for record in [json.loads(entry)]}
    pictures = sorted(EVIDENCE.glob("*.png"))
    assert len(pictures) == len(LABELS) and set(routes) == {file.name for file in pictures}
    manifest = []
    for file, (title, result) in zip(pictures, LABELS, strict=True):
        data = file.read_bytes()
        assert data[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" and data[-8:-4] == b"IEND"
        width, height = struct.unpack("!II", data[16:24])
        manifest.append({**routes[file.name], "screen": title, "result": result, "width": width, "height": height,
                         "sha256": hashlib.sha256(data).hexdigest()})
    (EVIDENCE / "manifest.sha256.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ["# Evidencia visual de Fase 5", "",
             "Capturas reales de Chrome con Playwright, datos sintéticos y PostgreSQL aislado.",
             "[Manifiesto SHA-256](manifest.sha256.json)", "",
             "| Pantalla | Rol | Ruta | Resultado | Resolución |", "| --- | --- | --- | --- | --- |"]
    for item in manifest:
        lines.append(f"| [{item['screen']}]({item['file']}) | {item['role']} | `{item['route']}` | "
                     f"{item['result']} | {item['width']} × {item['height']} |")
    (EVIDENCE / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(manifest)} imágenes inventariadas.")


if __name__ == "__main__":
    main()
