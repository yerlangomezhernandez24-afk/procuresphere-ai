# Arquitectura final

```mermaid
flowchart LR
  U[Usuarios y proveedores] --> R[React y TypeScript]
  R --> A[FastAPI local]
  A --> P[(PostgreSQL 17)]
  W[Workflow worker] --> P
  I[Integration worker] --> P
  I <-->|HTTP firmado| E[ERP sandbox]
  E --> B[(SQLite)]
  E -->|Propuesta firmada| A
```

El monolito modular mantiene compras, sourcing, recepción, facturación, conciliación, revisión y auditoría en PostgreSQL. Las decisiones del negocio son transaccionales y la integración entrega desde una Outbox persistente con leases. Inbox autentica los bytes y da acceso a revisión humana. ERP conserva idempotencia en un almacenamiento separado. Una actividad incierta no se sustituye mediante un identificador nuevo.

La analítica extrae cohortes UTC bajo REPEATABLE READ, firma la carga por SHA-256 y conserva granularidades de orden, recepción y factura. El DFG usa eventos observados. El what-if usa Decimal y se limita a sus propios registros. El transporte aporta métricas distintas de los indicadores financieros.

Inteligencia documental, recuperación textual y MCP conservan contratos deterministas. Los agentes generativos permanecen bloqueados. El laboratorio es experimental y usa datos sintéticos. El perfil local usa Python, FastAPI, SQLAlchemy, PostgreSQL, SQLite, React, TypeScript y Vite.

[Capacidades](product/FINAL_CAPABILITY_MATRIX.md) · [Operación](DEPLOYMENT_AND_RECOVERY.md) · [Seguridad](SECURITY_AND_LIMITATIONS.md)
