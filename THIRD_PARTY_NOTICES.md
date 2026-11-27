# Avisos de terceros

El código original conserva sus propias condiciones. Las dependencias se instalan por separado desde sus locks y retienen los avisos de sus distribuidores. El paquete fuente incluye declaraciones y manifiestos, sin redistribuir paquetes instalados, el binario portátil de PostgreSQL, pesos de modelos ni n8n.

| Componente | Fuente de licencias y avisos |
| --- | --- |
| Python, FastAPI, SQLAlchemy, Pydantic y dependencias | Metadatos de las distribuciones instaladas y sus archivos de licencia. |
| PostgreSQL portable | Licencia de PostgreSQL y condiciones del distribuidor del binario. El instalador verifica SHA-256. |
| SQLite del ERP | SQLite se usa mediante el módulo sqlite3 de Python. Revisar los avisos de la distribución del runtime. |
| React, Vite, TypeScript y React Flow | Metadatos declarados por cada paquete npm. |
| Lucide e Inter | Licencias y avisos de sus proyectos originales. Inter se instala desde Fontsource. |
| MCP | Licencia del SDK de Python y avisos de sus distribuciones. |
| n8n, Ollama y modelos | Componentes opcionales fuera de la distribución, con condiciones propias. |

[SBOM CycloneDX](docs/security/sbom.cdx.json) · [Revisión de cumplimiento](docs/security/LICENSE_COMPLIANCE_REPORT.md)
