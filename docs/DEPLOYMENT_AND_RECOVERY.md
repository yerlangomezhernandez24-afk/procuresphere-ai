# Instalación y recuperación

El entorno estable 0.5.0 utiliza sus puertos y esquema previos. Para probar la candidata, utilizar la sesión aislada del Hub.

```powershell
./scripts/Install-Local.ps1 -InstallPostgres
# Solo si el clúster local todavía no está inicializado
./scripts/Initialize-Postgres.ps1 -CandidateOnly
./scripts/Start-IntegrationSandbox.ps1 -Session 070000000001
./scripts/Test-IntegrationHealth.ps1 -Session 070000000001
./scripts/Test-Health.ps1 -ExpectAutomation
```

En una máquina de ensayo o para un segundo clúster, se puede establecer PROCURE_POSTGRES_HOME al directorio absoluto del clúster nuevo antes de instalar. Elegir un puerto libre con Initialize-Postgres -CandidateOnly -Port y conservar la variable en el proceso donde se arranquen o detengan los servicios. La inicialización de candidata crea el clúster cuando falta. La opción CandidateOnly deja la base operativa fuera de esa inicialización. Usar Test-Health solo en un equipo donde ya exista la instalación operativa del proyecto. Para pruebas automatizadas:

```powershell
./scripts/Test-Local.ps1 -Browser chrome
./scripts/Test-IntegrationE2E.ps1
./scripts/Test-IntegrationBrowser.ps1
$env:PYTHONPATH = 'backend'
./backend/.venv/Scripts/python.exe ./scripts/Test-IntegrationRecovery.py
./backend/.venv/Scripts/python.exe ./scripts/Test-ReleaseRetention.py
Remove-Item Env:PYTHONPATH
```

La carga requiere memoria disponible y usa puertos y bases de ensayo propios. La herramienta se detiene por presión de RAM o fallos del sistema:

```powershell
./scripts/Test-ReleaseLoad.ps1 -Minutes 30
```

El ERP conserva SQLite WAL en el perfil local de su sesión. Un respaldo de PostgreSQL incluye el contenido de los documentos, metadatos, auditoría, workflow, snapshots y mensajes. Un respaldo del ERP usa SQLite Backup API. Mantener ambos archivos, perfil de configuración autorizado, versión del código, credenciales sintéticas y bóveda DPAPI del usuario. La bóveda requiere la cuenta Windows que pueda abrirla. Por separado, preservar los locks y los manifiestos de huellas.

Para restaurar, crear base independiente y comprobar la revisión. Importar con pg_restore y --exit-on-error. Comparar conteos y SHA-256 de filas ordenadas, usando columnas históricas cuando la revisión agrega una columna. Probar integridad de SQLite, iniciar ERP, API y workers de la sesión de recuperación y abrir un expediente de prueba. El rollback consiste en regresar al código anterior y restaurar su respaldo en otra base. Para reiniciar la operativa 0.5.0, usar el código 0.5.0 archivado en phase4-pre-phase5-20261126T044202Z del perfil local. El código candidato actual requiere 20261126_08. Verificar la huella del ZIP antes de extraerlo en un directorio separado. Usar los scripts y el lock de esa versión, junto con la revisión 20261125_04, durante una ventana controlada. El clúster operativo queda fuera de los comandos candidatos. [Mediciones de restauración](testing/PHASE_7_BASELINE_AUDIT.md)

```powershell
./scripts/Stop-IntegrationSandbox.ps1 -Session 070000000001
```
