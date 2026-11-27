# Inventario definitivo de capacidades

| Capacidad | Clasificación | Ruta y API | Datos, autorización y evidencia |
| --- | --- | --- | --- |
| Autenticación, organizaciones, membresías | IMPLEMENTED_AND_VERIFIED | Inicio, Membresías · /auth, /organizations, /memberships | Usuario, cookie y rol activo. Pruebas enterprise y de revocación. |
| Solicitudes, aprobación y presupuesto | IMPLEMENTED_AND_VERIFIED | Solicitudes, Aprobaciones, Presupuestos · /requisitions, /budgets | Solicitud, revisión y reserva. Roles separados. Oráculos de competencia por saldo. |
| Proveedores y portal | IMPLEMENTED_AND_VERIFIED | Proveedores y Portal · /suppliers, /supplier-portal | Perfil, invitación y participación externa segregada por proveedor. |
| RFQ, cotización y adjudicación | IMPLEMENTED_AND_VERIFIED | Cotizaciones · /rfqs | Ítems, revisiones, evaluación y adjudicación. Compras, proveedor y aprobación. |
| Órdenes, recepciones y compromisos | IMPLEMENTED_AND_VERIFIED | Compras y Compromisos · /purchase-orders, /procurement | Emisión, cantidad oficial, reserva convertida e idempotencia. |
| Documentos, facturas y conciliación | IMPLEMENTED_AND_VERIFIED | Documentos y Cuentas por pagar · /documents, /invoices, /ap | PDF/XML/JSON, revisión, impuestos, tolerancia, comparación y evidencias de tres vías. |
| Excepciones y decisión financiera | IMPLEMENTED_WITH_LIMITATIONS | Excepciones y Revisión financiera · /ap/invoice-exceptions, /invoices | Decisión humana simulada. Pago real fuera del alcance. |
| Contratos comerciales | NOT_IMPLEMENTED | — | Documento tipado comercial no constituye gestión contractual. |
| Workflow Studio y worker | IMPLEMENTED_AND_VERIFIED | Studio y Automatización · /workflows, /automation | Modelo versionado, revisión humana, timers y recuperación en PostgreSQL. |
| Inteligencia documental, conocimiento y citas | IMPLEMENTED_AND_VERIFIED | Inteligencia local · /ai | Extracción determinista y recuperación autorizada. |
| MCP | IMPLEMENTED_WITH_LIMITATIONS | Área Herramientas · servidor MCP local | Acotado a herramientas de lectura y recursos concedidos. |
| Gobierno de IA | IMPLEMENTED_AND_VERIFIED | Capacidades, evaluaciones y agentes · /ai | Distingue determinismo y generación bloqueada. |
| Laboratorio generativo | EXPERIMENTAL | Laboratorio · /ai | Histórico de pruebas sintéticas. |
| Siete agentes generativos | DISABLED | Catálogo · /ai | NO_GO operativo. |
| BI, minería de procesos, SLA y simulación | IMPLEMENTED_WITH_LIMITATIONS | Analítica empresarial · /analytics | Snapshot, DFG, seis perspectivas, reglas de secuencia, tiempo natural y escenarios Decimal. |
| Informes y exportaciones | IMPLEMENTED_AND_VERIFIED | Informes, Outbox · /analytics, /integration | CSV/JSON de analítica y JSON de integración, permiso de tenant y huella. |
| Integration Hub y ERP sandbox | IMPLEMENTED_AND_VERIFIED | Control → Hub · /integration y /v1/events del ERP | Outbox, Inbox, HMAC, reintentos, corrección revisada, DLQ y trazas. ERP genérico local. |
| Retención | IMPLEMENTED_WITH_LIMITATIONS | Hub → Retención · /integration/retention | Vista previa en el producto. Archivo y recuperación en ensayo sintético. |
| Auditoría | IMPLEMENTED_AND_VERIFIED | Control → Auditoría · /audit-events | Estados, identidad y correlación acotadas al tenant. |
| n8n | NOT_IMPLEMENTED | — | Evaluación opcional NOT_VALIDATED. |

[Autorización](../security/AUTHORIZATION_MATRIX.md) · [Pruebas y cierre](../FINAL_TECHNICAL_REPORT.md)
