# Aceptación de Fase 7

El alcance es una demostración local sobre datos sintéticos y servicios de ProcureSphere AI. Los dictámenes se registran por dimensión en el informe final.

| Criterio | Estado | Evidencia de aceptación |
| --- | --- | --- |
| Baseline, versión operativa y regresión | Aprobado | Regresión de la candidata archivada y nueva, estado de 0.5.0 y comparación de 50 y 69 tablas restauradas por huella. [Baseline](PHASE_7_BASELINE_AUDIT.md) |
| Modelo de amenazas, riesgos y permisos | Evaluado con límites de RLS y TLS compartido | STRIDE sobre transporte, API, proveedores, workers, artefactos y datos. Revisión de roles, sesiones, almacenamiento y límites de TLS y RLS. [Amenazas](../security/THREAT_MODEL.md) · [Riesgos](../security/SECURITY_RISK_REGISTER.md) · [Autorización](../security/AUTHORIZATION_MATRIX.md) |
| Aislamiento por organización y proveedor | Aprobado en las rutas ensayadas | Regresión de rutas internas y portal. Persistencia acotada por organización. Revocación probada con sesiones activas. Captura de acceso denegado. [Regresión](PHASE_7_TEST_INVENTORY.md) · [Navegador](evidence-phase7/README.md) |
| Integridad, concurrencia y durabilidad | Aprobado | Reservas, compromisos, adjudicación, recepción, conciliación y simulación con oráculos. Reinicio de procesos independientes de workflow e integración. [Informe](../FINAL_TECHNICAL_REPORT.md) |
| Reemisión | Aprobado con bloqueo de efectos inciertos | Rechazo previo al efecto, revisión por otra identidad, duplicación, acuse perdido, huella original intacta y una orden externa. Bloqueo con efecto indeterminado o confirmado. [Informe](../FINAL_TECHNICAL_REPORT.md) |
| Retención | Aprobado dentro de la base sintética | Vista previa de producto y un ejercicio de archivado con exclusión por conservación, repetición, auditoría y restauración. Solo se eliminaron filas elegibles de una base sintética del ensayo. [Retención](PHASE_7_RETENTION_AND_RECOVERY.md) |
| Carga y consistencia | Aprobado dentro del alcance medido | 1, 5, 10 y 20 sesiones en rampa, lecturas y escrituras, medición de duración sostenida y verificación empresarial posterior. [Resultados](PHASE_7_PERFORMANCE.md) |
| Dependencias y licencias | Inspeccionado | SBOM de 163 componentes contra esquema CycloneDX 1.6. Cero alertas conocidas en los locks durante esta auditoría. Licencia del código propio y avisos conservados. [Revisión](../security/LICENSE_COMPLIANCE_REPORT.md) |
| Instalación, migración y restauración | Aprobado | Entornos Python y npm nuevos, conjuntos sintéticos nuevos, recuperación de PostgreSQL y SQLite, migraciones de instalación y copias pobladas. [Operación](../DEPLOYMENT_AND_RECOVERY.md) · [Baseline](PHASE_7_BASELINE_AUDIT.md) |
| Experiencia y accesibilidad | Evaluado en las vistas seleccionadas | Chrome en escritorio, tablet y móvil. Playwright y axe-core con resultados limitados a las vistas y estados probados. [Evidencia](evidence-phase7/README.md) |
| IA, n8n y finanzas | Bloqueos y simulación comprobados | Siete agentes generativos en NO_GO, continuidad sin LLM y flujo financiero simulado. n8n permanece NOT_VALIDATED. [Inventario](../product/FINAL_CAPABILITY_MATRIX.md) |
| CI, Git y paquete fuente | CI preparada. Identidad y autorización pendientes | Workflow localmente revisado, CI remota sin ejecutar, Git sin identidad autorizada y paquete fuente con manifiesto SHA-256. [Estado](../RELEASE_READINESS.md) · [Manifiesto](../../PUBLICATION_MANIFEST.md) |

| Documentación y publicación | Entregada con registro local | Informe, guion, caso de estudio, criterios de aceptación e inventario. El repositorio y el ZIP se conservaron localmente. [Dictámenes](../FINAL_TECHNICAL_REPORT.md) |
