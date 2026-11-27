# Registro de riesgos

| ID | Severidad | Hallazgo y aplicabilidad | Disposición |
| --- | --- | --- | --- |
| R01 | HIGH | Un proceso en el puerto reservado podía simular un acuse válido en el perfil anterior, si conocía los identificadores y bytes. | El worker valida HMAC, código HTTP, identidad y huella de la respuesta. Las pruebas rechazan respuestas 200 y 422 sin firma. |
| R02 | HIGH | Un reenvío corregido con historial incierto podría duplicar efectos externos. | Reemisión restringida a rechazo local previo al envío o rechazo previo al efecto firmado. Conserva el mensaje original y exige revisión independiente. |
| R03 | MEDIUM | Una revocación concurrente podía quedar entre autorización y nueva escritura. | La sesión se coordina por lock transaccional y las escrituras mantienen la membresía seleccionada. Las sesiones existentes se prueban tras revocación. |
| R04 | HIGH compartido | El rol de aplicación tiene permisos de tabla y la segregación de filas depende de las consultas de dominio. El operador portátil tiene superusuario. | RLS se evaluó como defensa posterior. Requiere contexto transaccional en todos los flujos, incluyendo workers, MCP, webhooks y recuperación. |
| R05 | HIGH compartido | HTTP del perfil local y una raíz DPAPI compartida por procesos del usuario. | Todo escucha en loopback. Para uso compartido hacen falta TLS verificado, credenciales independientes, política de rotación y gestión del host. |
| R06 | MEDIUM | Los binarios documentales sintéticos son exportables a roles autorizados. Un parser consume datos no confiables. | Extensión y contenido, tamaños, hashes, XML seguro y procedencia. Un entorno compartido requiere cuarentena y sandbox adicional de parseo. |
| R07 | MEDIUM | Retirar identidad o evidencia de reenvíos perjudicaría deduplicación y obligaciones de conservación. | Endpoint operativo en vista previa. La única ejecución sobre filas aplica a una base sintética creada por el ensayo, con reserva de retención y restauración. |
| R08 | MEDIUM | Dependencias con pin de versión pero sin hashes de ruedas Python. | SBOM, npm integrity, comparación de locks, auditorías de advisories. Reproducibilidad binaria y firma del paquete pendientes. |
| R09 | LOW | Flujo de datos reales y capacidades generativas dependen de puertas de producto. | Los siete agentes generativos conservan NO_GO. Inferencia y n8n quedan fuera de los requisitos de arranque. |
| R10 | LOW | La interfaz móvil requiere desplazamiento horizontal en tablas con muchos campos. | El desplazamiento queda dentro de una región accesible por teclado. Grafo con controles y alternativa tabular. |

No se emitió certificación externa. El dictamen local se circunscribe a datos sintéticos, servicios propios y rutas evaluadas.
