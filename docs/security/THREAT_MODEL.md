# Modelo de amenazas

Se usa STRIDE sobre flujos de datos y fronteras. Los activos prioritarios son transacciones empresariales, saldo e idempotencia, membresías, sesiones, archivos de factura, snapshots, credenciales de conectores, bytes firmados, auditoría y material de publicación.

```mermaid
flowchart LR
    Staff[Compras, AP y recepción] --> Web[React en loopback]
    Supplier[Proveedor sintético] --> Web
    Web --> API[FastAPI y políticas por operación]
    API --> PG[(PostgreSQL por organización)]
    Worker[Worker de workflow] --> PG
    Hub[Worker de integración] --> PG
    Hub <-->|HTTP y HMAC| ERP[ERP sandbox]
    ERP --> SQL[(SQLite separado)]
    ERP -->|Webhook firmado| API
    MCP[MCP de lectura] --> API
```

| STRIDE | Frontera y entradas | Control observado |
| --- | --- | --- |
| Suplantación | Usuario, sesión, proveedor y webhook | Argon2, cookies protegidas, CSRF, revocación de sesión, comprobación de membresía, HMAC con vigencia y contexto. |
| Manipulación | Commit financiero, payload, documentos y exportaciones | PostgreSQL parametrizado, Decimal y NUMERIC, claves compuestas, huellas, firma de cuerpo y respuesta, validación cerrada. |
| Repudio | Decisión financiera, reemisión y revisión | Auditoría por identidad, correlación, versiones, dos identidades para reemisión y evidencia de recepción. |
| Divulgación | Descargas, logs, material de entrega y SQLite | Consultas acotadas por tenant, archivos minimizados, DPAPI, claves excluidas y paquete de entrega seleccionado. |
| Denegación | PDF/XML/JSON, colas, credenciales, API y consultas de volumen | Límites de cuerpo y sesiones, fuentes de eventos filtradas, tiempos de consulta, reintentos limitados y control de presión. |
| Escalamiento | Roles, UUID ajenos, nodos, herramientas MCP e IA | Autorización en backend, segregación financiera, aprobación de correcciones separada y generación cerrada. |

El navegador y la red constituyen fronteras distintas, incluso en loopback. Los procesos del mismo usuario Windows pueden compartir los permisos del propietario. El registro asociado contiene los riesgos aplicables y las condiciones para un escenario compartido. [Registro](SECURITY_RISK_REGISTER.md) · [Sesiones OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
