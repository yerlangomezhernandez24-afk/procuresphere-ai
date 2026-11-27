# ProcureSphere AI

**Inteligencia de compras empresariales y orquestación de workflows**

ProcureSphere AI demuestra en un entorno local cómo compras, recepción, cuentas por pagar y un sistema externo pueden trabajar sobre registros consistentes cuando las aprobaciones, las recepciones parciales y los reintentos ocurren en momentos distintos.

Demostración local con datos sintéticos. Sin despliegue de producción. La versión candidata es `1.0.0-rc.1`. [English](README.md) · [Caso de estudio](docs/CASE_STUDY_PROCURESPHERE_AI.md) · [Galería](docs/testing/evidence-phase7/README.md)

![Entregas y recepción en el Integration Hub](docs/testing/evidence-phase7/integration/01-resumen.png)

## Ciclo Source-to-Pay

| Área | Capacidad demostrada |
| --- | --- |
| Compras | Solicitar, aprobar, reservar presupuesto, homologar proveedores, comparar cotizaciones, adjudicar, emitir órdenes y registrar recepciones. |
| Cuentas por pagar | Verificar evidencia PDF, XML y JSON. Conciliar orden, recepciones y factura. Gestionar excepciones y registrar una decisión financiera simulada. |
| Workflows durables | Modelar y publicar definiciones versionadas con temporizadores, espera de eventos, leases y revisión humana independiente. |
| Inteligencia documental y MCP | Recuperar citas y evidencias autorizadas, revisar extracciones deterministas y consultar herramientas locales de lectura por MCP. |
| Analítica y minería de procesos | Crear instantáneas trazables, explorar variantes y SLA, simular escenarios y exportar evidencia con huellas. |
| ERP sandbox | Enviar órdenes por HTTP a un ERP genérico con SQLite, verificar acuses firmados, revisar recepciones y seguir la correlación de eventos. |

La IA generativa permanece en laboratorio y está deshabilitada para uso operativo. Los siete agentes conservan `NO_GO`. n8n sigue como opción sin validar. [Inventario](docs/product/FINAL_CAPABILITY_MATRIX.md) · [Historial de evaluación generativa](docs/AI_EVALUATION_HISTORY.md)

## Arquitectura

React y TypeScript se conectan a FastAPI y PostgreSQL mediante una API local. SQLAlchemy coordina las transacciones del negocio y los eventos salientes. Los workers recuperan leases y esperas persistentes. El ERP genérico guarda sus entregas en SQLite separado. El Inbox separa el acuse de transporte de la decisión humana. [Arquitectura](docs/ARCHITECTURE_FINAL.md) · [Autorización](docs/security/AUTHORIZATION_MATRIX.md) · [Amenazas](docs/security/THREAT_MODEL.md)

## Instalación en Windows

Usá PowerShell 7.3+, Python 3.12 y Node 24 o Node 22.12+ desde la raíz del repositorio extraído. Este ejemplo crea un clúster PostgreSQL propio y verifica la huella del binario portable.

```powershell
$env:PROCURE_POSTGRES_HOME = [IO.Path]::GetFullPath('.runtime/demo-postgres')
./scripts/Install-Local.ps1 -InstallPostgres
./scripts/Initialize-Postgres.ps1 -CandidateOnly -Port 55458
./scripts/Start-IntegrationSandbox.ps1 -Session 071000000001 -ApiPort 18281 -ErpPort 18282 -WebPort 15281
./scripts/Test-IntegrationHealth.ps1 -Session 071000000001 -ApiPort 18281 -ErpPort 18282 -WebPort 15281
```

Abrí [el espacio de trabajo local](http://127.0.0.1:15281/) y usá las cuentas sintéticas generadas por el script. Podés comparar ofertas, seguir una orden hasta el ERP, revisar una recepción o rastrear los eventos de una instantánea analítica. [Demostración guiada](docs/DEMO_RECRUITER_PROCURESPHERE_AI.md) · [Operación, detención y recuperación](docs/DEPLOYMENT_AND_RECOVERY.md)

## Verificación y rendimiento

```powershell
./scripts/Install-Local.ps1 -InstallChromium
./scripts/Test-Local.ps1 -Browser chromium
./scripts/Test-IntegrationE2E.ps1
./scripts/Test-IntegrationBrowser.ps1 -Browser chromium
```

La aceptación de Fase 7 registró 110 casos backend únicos y 20 de navegador. En un equipo Windows, cinco sesiones sostenidas durante 30 minutos completaron 7.334 lecturas con P95 de 35,78 ms. Se cotejaron 13 órdenes entre PostgreSQL y ERP, con cero errores inesperados y cero órdenes duplicadas. [Informe técnico](docs/FINAL_TECHNICAL_REPORT.md) · [Rendimiento](docs/testing/PHASE_7_PERFORMANCE.md)

## Estructura

| Ruta | Contenido |
| --- | --- |
| `backend/` | API, dominio, migraciones, workers, MCP y pruebas |
| `frontend/` | Aplicación React y recorridos de navegador |
| `scripts/` | Instalación, salud, recuperación y verificación en Windows |
| `docs/` | Arquitectura, riesgos, rendimiento y evidencia |
| `.github/workflows/` | Verificación de GitHub Actions en Windows |

El alcance aprobado se limita a demostración sintética y local. Para un despliegue compartido quedan por validar TLS dedicado, controles adicionales de aislamiento y operación. [Seguridad y limitaciones](docs/SECURITY_AND_LIMITATIONS.md) · [Estado de entrega](docs/RELEASE_READINESS.md)

El código propio se publica bajo la [licencia MIT](LICENSE). Consultá los [avisos de terceros](THIRD_PARTY_NOTICES.md) y el [SBOM CycloneDX](docs/security/sbom.cdx.json).
