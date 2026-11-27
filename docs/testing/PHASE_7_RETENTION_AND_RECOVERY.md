# Retención y recuperación en Fase 7

| Colección | Tramo sugerido para revisión | Preservación |
| --- | --- | --- |
| Auditoría, documentos verificados | 730 días | Conservar expedientes abiertos, hashes, versiones y relaciones. |
| Eventos, analítica, escenarios, evaluaciones y reemisiones | 365 días | Preservar linaje, originales, acuses y fuentes de decisión. |
| Inbox, DLQ reconocida e idempotencia | 365 días | No remover claves que bloquean reenvíos tardíos. La vista lista candidatos de antigüedad. |
| Outbox entregada, intentos y exportaciones | 180 días | Cotejar hashes, referencias pendientes y ventanas de deduplicación. |
| Logs y temporales | 30 o 7 días | Conservación manual si respaldan un incidente. |

El ensayo crea una base propia con tres exportaciones de una instantánea sintética. Identifica una con antigüedad suficiente, excluye por separado una reciente y otra con bloqueo de conservación. El archivo se escribe antes de retirar la fila y se registra auditoría. La repetición queda vacía. La restauración verifica SHA-256 y repone una fila; una segunda restauración queda en cero. Los puertos y las bases estables quedan fuera de la operación. [Código de ensayo](../../scripts/Test-ReleaseRetention.py)

La restauración de PostgreSQL en copias de 69 tablas tardó entre 2,126 y 2,362 segundos para la fase de importación. El resultado incluyó comprobaciones lógicas de filas. El punto de recuperación del volcado es su instantánea consistente. El tiempo total de recuperación depende de copia, importación, validación, arranque y revisión humana. Estas medidas no establecen un objetivo de recuperación para una instalación compartida. [Base de medición](PHASE_7_BASELINE_AUDIT.md)

El riesgo operativo clave es que eliminar una huella de recepción o una clave idempotente permitiría otro efecto cuando se reenvíe un mensaje. La política real debe conservar ese registro y pasar por autorización y verificación de dependencias. El API solo ofrece vista previa de retención. [Procedimiento de recuperación](../DEPLOYMENT_AND_RECOVERY.md)
