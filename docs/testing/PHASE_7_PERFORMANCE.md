# Rendimiento de Fase 7

La máquina de ensayo usa un Ryzen 7 7730U, 8 núcleos y 16 hilos, 15,34 GiB de RAM y PostgreSQL 17.12. Se usa Windows con dos procesos de servicio y un worker de integración en loopback para el perfil sostenido. Los objetivos previos fueron cero errores inesperados, ausencia de inconsistencias empresariales y mantener al menos 1 GiB disponible. El perfil prueba 1, 5, 10 y 20 sesiones, seguidas por cinco sesiones sostenidas. El perfil sostenido usa API, ERP y worker de integración. La capacidad del worker de automatización se midió por separado en su ensayo de recuperación.

El conjunto alterna dashboard, directorio, órdenes, estado de integración, snapshot, DFG y descarga. Las escrituras programadas ejecutan solicitud, aprobación, orden autorizada, recepción, conciliación, snapshot y reporte. Se alterna recepción interna y propuesta firmada desde el ERP. Diez identidades sintéticas se distribuyen entre sesiones. Se mide CPU, memoria, conexiones, espera de locks, deadlocks, cola, latencia y throughput. El conjunto de órdenes se mantiene acotado para que no se agote el presupuesto de los fixtures.

En la primera rampa se observaron 346 lecturas a 20 sesiones, mediana 25,11 ms, P95 160,12 ms, P99 229,83 ms y 32,71 solicitudes/s. El tramo sostenido se interrumpió a los ocho segundos al observar 704.516.096 bytes disponibles. Las invariantes de ese intento pasaron y las medidas se conservan como parciales. El segundo intento inició sin frontend ni worker de automatización. A 20 sesiones se observaron 344 lecturas, mediana 27,43 ms, P95 152,11 ms, P99 224,18 ms y 32,62 solicitudes/s. El tramo de cinco sesiones completó 956 lecturas en 234,2 s, con mediana 17,76 ms, P95 35,35 ms y P99 49,79 ms. Se detuvo al medir 962.166.784 bytes libres. No hubo errores de HTTP ni deadlocks. Las tres órdenes, recepciones, conciliaciones y entregas comprobaron consistencia y cero ítems en cola.

El tercer intento terminó sin activar el límite de recursos. La rampa y el tramo sostenido duraron 1.850,8 s. El tramo de cinco sesiones duró 1.801,2 s.

| Sesiones | Duración | Lecturas | P50 | P95 | P99 | Lecturas/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 12,1 s | 21 | 17,37 ms | 29,17 ms | — | 1,74 |
| 5 | 12,2 s | 105 | 19,37 ms | 33,36 ms | 133,82 ms | 8,57 |
| 10 | 12,5 s | 210 | 24,92 ms | 56,99 ms | 166,39 ms | 16,82 |
| 20 | 12,6 s | 411 | 26,22 ms | 125,40 ms | 196,15 ms | 32,68 |
| 5 sostenidas | 1.801,2 s | 7.334 | 17,64 ms | 35,78 ms | 51,91 ms | 4,07 |

La CPU máxima muestreada fue 38,95 %. La RAM disponible mínima fue 2,53 GiB. El máximo observado fue siete conexiones en la base de ensayo. Hubo cero errores HTTP inesperados, esperas de lock, deadlocks y pendientes de Outbox al final. La rampa y el tramo sostenido usan cadencias controladas distintas. Las cifras describen el perfil ensayado.

Se completaron 13 órdenes, 13 recepciones y 13 conciliaciones a revisión, con cinco recepciones aplicadas desde Inbox. Se comprobaron importes, reservas y cantidades. El contraste de solo lectura durante el cierre constató las mismas 13 órdenes en PostgreSQL y en el ERP y 13 entregas sin duplicación. Verificó también 13 emisiones y 13 recepciones en auditoría, 13 snapshots, 13 exportaciones por SHA-256 y cero tareas abiertas o escrituras de órdenes en otra organización. La sesión de ensayo liberó API, ERP y worker. [Métricas](evidence-phase7/load-summary.json) · [Consistencia](evidence-phase7/load-consistency.json) · [Comandos y recuperación](../DEPLOYMENT_AND_RECOVERY.md)
