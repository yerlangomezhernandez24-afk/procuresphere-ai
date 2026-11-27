# Inventario de pruebas

| Familia | Instrumento | Garantías ejercitadas |
| --- | --- | --- |
| Dominio, API y PostgreSQL | pytest, cliente local y conexiones de ensayo | Roles, sesión, proveedor, saldos, tres vías, concurrencia, auditoría y controles de entrada. |
| Durabilidad | Procesos identificados, PostgreSQL y SQLite | Trabajo asignado, espera, caída, nuevo lease, reconocimiento y reintento del mismo mensaje. |
| Reemisión | API, ERP y workers reales | Evidencia de no efecto, propuesta repetida, revisión independiente, rechazo del reenvío inseguro y bytes originales intactos. |
| Analítica | pytest y Chrome | Denominadores, granularidad, snapshot concurrente, DFG, duración, SLA, exportación, aislamiento y simulación. |
| Gobierno de IA | pytest y Chrome | Evidencia determinista y gates. Evaluaciones de modelos permanecen históricas. |
| Retención | Script PostgreSQL sintético | Vista previa, bloqueo de conservación, archivado, auditoría, repetición y restauración. |
| Navegador | Playwright en Chrome | Source-to-Pay, integración, BI, seguridad, workflow y gobierno. |
| Recursos | Carga local controlada | Cadencia, mezcla, presión, latencia y consistencia final. |

## Recorridos observados en Chrome

| Escenario | Cobertura observada |
| --- | --- |
| A · Source-to-Pay | Compras recorrió solicitud, reserva, proveedor, RFQ, adjudicación, orden y recepción. Facturación ejercitó original documental, escalón parcial, excepción, segunda recepción, conciliación y revisión simulada. Se usaron bases independientes por suite. |
| B · Integración | Desde un conector configurado en Chrome se verificaron Outbox, entrega, un único registro ERP, Inbox, revisión independiente, traza y DLQ. El ensayo de pérdida de acuse se ejecutó en el ERP propio y se cotejó el resultado con la API durante el recorrido. |
| C · Inteligencia empresarial | Chrome generó snapshots y mostró indicador, grafo, variantes, SLA, simulación, exportación y linaje. PostgreSQL verificó exactitud y aislamiento en las pruebas de dominio. |
| D · Seguridad | La UI mostró acceso denegado y el conjunto de pruebas directas comprobó ámbitos, roles, UUID conocido, webhook inválido y operación financiera prohibida. |
| E · Generación bloqueada | Gobierno e integración mostraron los siete agentes en NO_GO, con revisión determinista, compras y analítica en funcionamiento. La configuración usó el perfil sin modelo. |
| F · Recuperación | El navegador siguió la interrupción y recuperación de ERP. Los scripts independientes ejercitaron reinicios PostgreSQL y de workers, restauración, fencing, tareas persistidas y ausencia de duplicados. |

El ensayo real de integración requiere el script dedicado u opción de entorno y queda excluido de una ejecución de pytest sin recursos de prueba. Las pruebas históricas de modelos no forman parte de un release gate empresarial. La auditoría E2E separa identidad, pruebas únicas y repeticiones. Cuatro casos de Compras y Facturación se omiten de forma explícita cuando Playwright selecciona el proyecto escritorio o móvil incompatible. Los dos intentos iniciales de arranque de estas suites agotaron 30 segundos antes de correr pruebas. Al repetir con puertos dedicados, ambas suites terminaron con éxito. En el recorrido ampliado de ERP, el primer intento comprobó entrega y continuidad de recepción, y agotó el tiempo total antes de validar el catálogo de agentes. La repetición con margen adicional completó los pasos y confirmó una sola orden y una sola entrega en ERP. [Informe](../FINAL_TECHNICAL_REPORT.md)
