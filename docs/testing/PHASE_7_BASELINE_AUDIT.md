# Fase 7 · Auditoría de partida

La instalación operativa respondió en API 8107, UI 5277 y PostgreSQL 55437, todos en loopback. Su versión era 0.5.0, en modo controlled_local con Alembic 20261125_04. La candidata previa respondió en API 18161, ERP 18162 y UI 15261, versión 0.8.0-rc.1 con Alembic 20261126_07. El proceso Ollama en 11434 quedó fuera de las peticiones de ensayo.

Antes del cambio de código se archivó el árbol y se restauró el volcado consistente de la base operativa. Las 50 tablas tuvieron los mismos conteos y SHA-256 de filas ordenadas. Se respaldaron también dos bases candidatas. La restauración de demostración de 69 tablas tomó 2.126 ms, después de un volcado de 834 ms. La histórica de 69 tablas tomó 2.362 ms, después de un volcado de 1.085 ms. SQLite del ERP pasó integrity_check y su volcado lógico coincidió. Estas observaciones corresponden a bases pequeñas.

Se comprobó el ZIP histórico de código 0.5.0 en el respaldo phase4-pre-phase5-20261126T044202Z del perfil local. Coincidieron las 300 huellas de archivo, la versión 0.5.0 y la revisión 20261125_04. El SHA-256 del ZIP es `cbf91409cb7683b9b28453932fe90b76d2bdb25a63797b926c7cef35cf7da125`. Este árbol archivado es la fuente de recuperación para reiniciar 0.5.0.

La regresión del código congelado ejecutó 107 pruebas en 691,91 s. Incluyó el ensayo optativo de procesos reales del ERP con IA deshabilitada. Se verificó por separado que dos roles PostgreSQL operan en condiciones distintas. procure_app tiene rol sin superusuario ni BYPASSRLS. procure_owner del clúster portátil tiene ambos.

En la base histórica restaurada se pidieron muestras sintéticas de las seis relaciones de integración antes de migrar. Se preservaron las 69 tablas previas, comparando columnas históricas en Outbox y huellas completas en las demás. La revisión nueva agregó una tabla. En otra copia de 0.5.0, se preservaron las 50 tablas previas al llegar a 70. El inventario incluye documentos binarios, facturas, workflows, snapshots, escenarios, exportaciones, registros de IA e integración.

Git conserva main sin primer commit, remoto ni identidad local autorizada. Se revisaron las exclusiones de credenciales, bases, modelos, caches, dependencias instaladas y logs. Los manifiestos privados están en .runtime/phase7-backup.json, .runtime/phase7-candidate-backup.json y .runtime/phase7-migrations.json.
