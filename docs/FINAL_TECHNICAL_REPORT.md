# ProcureSphere AI · Fase 7

## Estado general

**COMPLETADA CON LIMITACIONES**. La candidata queda lista para evaluación local. Su alcance incluye compras, documentos, workflows durables, analítica y un ERP genérico de ensayo. [Matriz de capacidades](product/FINAL_CAPABILITY_MATRIX.md)

## Estado y versiones

La candidata de demostración se identifica como 1.0.0-rc.1 con revisión PostgreSQL 20261126_08. La instalación operativa conserva 0.5.0, modo controlled_local y revisión 20261125_04. Al cierre, la sesión 070000000001 respondió en UI 15261, API 18161 y ERP 18162. Los listeners de ambos perfiles se verificaron en 127.0.0.1. Las pruebas usan copias o bases de ensayo. Los 154 archivos de aplicación, migraciones, locks y configuración de compilación coincidieron por SHA-256 entre la copia limpia y el árbol de entrega. La huella agregada de sus entradas ordenadas es `1b9b58aeb309894a83269c6e991c06044a9e1b1b43b486d817dba0dc97fd5702`. [Baseline y migraciones](testing/PHASE_7_BASELINE_AUDIT.md) · [Inventario](product/FINAL_CAPABILITY_MATRIX.md) · [Criterios](testing/PHASE_7_ACCEPTANCE.md)

## Inventario

La plataforma incluye autenticación y membresías, Source-to-Pay, cuentas por pagar, workflows, conocimiento y evidencia documental, BI, minería de procesos y ERP sandbox. La matriz separa funcionalidades verificadas, experimentales, deshabilitadas y ausentes. Las operaciones financieras son simuladas. [Inventario](product/FINAL_CAPABILITY_MATRIX.md)

## Seguridad

Los hallazgos HIGH de reemisión incierta y acuses sin autenticación quedaron corregidos para el ERP local. El hallazgo MEDIUM de revocación concurrente se cerró con coordinación transaccional. Se autentican los acuses ERP y los rechazos previos a un efecto. El worker vuelve a comprobar el alcance y la versión del conector antes de enviar. Se preserva la separación de membresías y se coordinan escrituras y revocación de sesión. Las pruebas de Fase 7 comprobaron el rechazo ante pérdida de autorización y respuestas de transporte sin firma. La protección de documentos, RLS, TLS y riesgos de un despliegue compartido quedan descritos por separado. [Modelo](security/THREAT_MODEL.md) · [Riesgos](security/SECURITY_RISK_REGISTER.md) · [Autorización](security/AUTHORIZATION_MATRIX.md)

## Integridad empresarial

La regresión usa PostgreSQL y oráculos de reservas, compromisos, recepción, conciliación e idempotencia. El flujo crítico verificó una orden de 30 unidades, dos recepciones de 28 y dos, y USD 3.000 de compromiso conservado. La conciliación usa asignaciones y estados oficiales del dominio. La decisión financiera es simulada.

## Durabilidad

Se ejercitaron interrupción previa y posterior al commit ERP, respuesta perdida, dos workers, recuperación de lease, petición duplicada y rechazo de firma. Una recepción oficial despertó la espera del workflow. Chrome repitió la pérdida de respuesta tras commit ERP y confirmó mediante la sonda una orden y una entrega externas. El ensayo de recuperación de workflow completó 16 ejecuciones sintéticas con dos workers, mantuvo una decisión financiera y conservó el libro. El reinicio de integración recuperó el intento 2 con los mismos bytes y descartó el lease expedido antes del reinicio.

## Integración

HTTP usa HMAC por alcance, identidad de mensaje, huella y vigencia. ERP guarda su propia deduplicación en SQLite. Inbox separa recepción de transporte y aplicación supervisada. Outbox y DLQ conservan estado, intentos y correlación. La reemisión usa el evento original, una versión posterior de mapeo, bytes y SHA-256 conservados, justificación y revisión independiente. El mensaje original conserva su estado y huellas. El ensayo además perdió el acuse del mensaje corregido y comprobó una sola orden en el ERP. Un mensaje con efecto desconocido o confirmado no se reemite por esta vía.

## Retención

Se incorporó la vista previa de documentos, idempotencia y correcciones. En la prueba controlada hubo un candidato, una exclusión por conservación y una por antigüedad. Una fila se archivó y restauró por huella. La repetición quedó en cero y se conservó una anotación de auditoría. El modo local del producto mantiene vista previa. [Política y recuperación](testing/PHASE_7_RETENTION_AND_RECOVERY.md)

## Pruebas y evidencia

| Suite | Ejecutadas | Aprobadas | Fallidas | Omitidas | Bloqueadas | Alcance |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Baseline pytest 0.8.0-rc.1 | 107 | 107 | 0 | 0 | 0 | Código archivado. 691,91 s y dos avisos Pydantic. |
| Regresión pytest 1.0.0-rc.1 | 107 | 107 | 0 | 0 | 0 | 695,87 s y tres avisos Pydantic. Incluye ERP en procesos independientes. |
| Seguridad Fase 7 | 3 | 3 | 0 | 0 | 0 | 11,20 s. Incluye revocación con escritura en curso. |
| ERP repetido | 2 | 2 | 0 | 0 | 0 | 86,27 s. Repetición de casos de regresión. |
| Python en instalación limpia | 5 | 5 | 0 | 0 | 0 | ERP (2), analítica (1), recepción y conciliación (1) y MCP (1). Repeticiones de regresión. |
| Vitest en instalación limpia | 5 | 5 | 0 | 0 | 0 | Incluye compilación TypeScript y Vite como verificación adicional. |
| Recuperación de workflow e integración, retención | 3 | 3 | 0 | 0 | 0 | Tres ensayos con procesos o bases propios. |
| Playwright Chrome | 20 | 20 | 0 | 4 | 0 | Studio base (10), Compras (2), Facturación (2), Workflow (2), Integración (1), Analítica (1), Gobierno (1) y axe (1). |
| Integración Chrome con pérdida real de acuse | 1 | 1 | 0 | 0 | 0 | Repetición ampliada de integración. El primer intento ampliado agotó el tiempo general después de comprobar la entrega. El recorrido completo pasó con el tiempo corregido. |

Los 110 casos únicos de pytest de la candidata incluyen las tres pruebas focales. Playwright omite combinaciones excluidas por proyecto de escritorio o móvil. Dos arranques iniciales de Chrome agotaron su tiempo de servicio, antes de ejecutar casos. Las suites de Compras y Facturación pasaron al repetirse con puertos dedicados. Se verificaron 100 capturas por SHA-256. [Inventario de pruebas](testing/PHASE_7_TEST_INVENTORY.md) · [Evidencia](testing/evidence-phase7/README.md)

## IA generativa y n8n

Los resultados históricos de modelos permanecen como evidencia de laboratorio. Se mantuvieron los siete agentes generativos en NO_GO y la configuración de prueba opera sin Ollama. n8n conserva NOT_VALIDATED. [Regresión](testing/PHASE_7_BASELINE_AUDIT.md)

## Rendimiento

El tercer ensayo completó 30 minutos sostenidos con cinco sesiones, 7.334 lecturas, P95 de 35,78 ms y cero errores inesperados. La rampa alcanzó 20 sesiones, 411 lecturas y P95 de 125,40 ms. Se verificaron 13 órdenes, 13 recepciones y 13 conciliaciones. Coincidieron las órdenes en PostgreSQL y el ERP, se verificaron los hashes de snapshots y exportaciones y no quedaron entregas pendientes. Los dos intentos anteriores se detuvieron en el umbral de RAM. [Perfil y resultados](testing/PHASE_7_PERFORMANCE.md)

## Dependencias y licencias

Se conserva el conjunto de dependencias fijadas. El SBOM CycloneDX combina Python, npm y PostgreSQL. Sus 163 componentes validaron contra el esquema oficial 1.6. Los escáneres de los locks reportaron cero alertas conocidas en 50 dependencias Python y 111 npm. La compilación registró un aviso de tamaño en el bloque principal de Vite. [SBOM y licencias](security/LICENSE_COMPLIANCE_REPORT.md) · [Avisos](../THIRD_PARTY_NOTICES.md)

## Instalación y recuperación

Se usaron un directorio, venv, árbol npm, base y cuentas de demostración nuevos. El arranque independiente creó un clúster PostgreSQL 17.12 en el puerto 55453. Antes de la sesión, solo existía la base de mantenimiento. API, UI, ERP y workers funcionaron con la sesión de prueba y se detuvieron al finalizar. El flujo desde la copia limpia arrancó los procesos y ejercitó identidad, HTTP, ERP, documentos, conciliación, analítica y MCP. Se restauraron un respaldo operativo y dos de ensayo. Se comprobó idempotencia de ERP, recuperación mediante servicios propios y preservación de PostgreSQL y SQLite. [Comandos](DEPLOYMENT_AND_RECOVERY.md) · [Resultados de restauración](testing/PHASE_7_BASELINE_AUDIT.md)

## CI/CD

La CI Windows usa acciones fijadas por commit, privilegio de lectura y credenciales efímeras. Se validó el YAML y se ejecutaron localmente frontend, regresión, procesos ERP y auditorías. El dictamen remoto es CI_REMOTE_NOT_EXECUTED. [Workflow](../.github/workflows/ci.yml)

## Git

La rama local main sigue sin primer commit, identidad autorizada ni remoto. La creación del primer commit está pendiente de una identidad proporcionada por el titular. [Configuración y estado](RELEASE_READINESS.md)

## Candidato publicable

El ZIP fuente se almacena en .runtime/release-final junto con una copia fuente separada. release-manifest.json enumera los tamaños y SHA-256 de cada archivo. seal.json, al lado del ZIP, contiene el número de archivos, bytes, huella SHA-256 del archivo y del manifiesto. El paquete excluye credenciales, datos operativos, logs, copias de seguridad, modelos y dependencias instaladas. [Selección y sellado](../PUBLICATION_MANIFEST.md)

## Dictámenes independientes

| Dimensión | Dictamen |
| --- | --- |
| ENTERPRISE_PLATFORM | GO |
| ANALYTICS_AND_PROCESS_INTELLIGENCE | GO_LOCAL_DEMO |
| ENTERPRISE_INTEGRATION | GO_LOCAL_DEMO |
| GENERATIVE_AI | NO_GO (siete agentes) |
| OPTIONAL_N8N | NOT_VALIDATED |
| SECURITY_LOCAL_DEMO | GO |
| PERFORMANCE_LOCAL | GO_WITHIN_TESTED_LIMITS |
| CLEAN_INSTALLATION | GO |
| PUBLICATION_TECHNICAL_READINESS | GO_WITH_DOCUMENTED_LIMITATIONS |
| PUBLICATION_AUTHORIZATION | PENDING_OWNER_AUTHORIZATION |
| PRODUCTION_READINESS | NOT_PRODUCTION_READY |

RLS integral, TLS para despliegues compartidos, auditoría externa y ejecución remota de CI quedan fuera de los dictámenes locales.

## Recomendación final

Opción A para el paquete fuente de evaluación, publicar después de autorización del titular y revisión de los límites documentados para ese alcance. La distribución se limita al código, documentación y evidencia sintética de una demostración local. El paquete permanece local al cierre de Fase 7.

## Próxima fase

La candidata permite preparar la colección exhaustiva de evidencia y el dossier de portafolio de Fase 8. [Guion de demostración](DEMO_RECRUITER_PROCURESPHERE_AI.md) · [Caso de estudio](CASE_STUDY_PROCURESPHERE_AI.md)
