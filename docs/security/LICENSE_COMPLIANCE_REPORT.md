# Revisión de dependencias y licencias

Se inventariaron dependencias Python fijadas, dependencias npm del lock y PostgreSQL portable. El SBOM usa CycloneDX 1.6. Las versiones provienen de los locks y paquetes instalados. El árbol de código fuente excluye dependencias instaladas y herramientas de auditoría. Se reportan licencias cuando los paquetes las declaran en metadatos. La única entrada sin metadatos de licencia automatizados corresponde al frontend del proyecto y se rige por LICENSE. El esquema oficial CycloneDX 1.6 validó los 163 componentes. La regeneración del SBOM reprodujo el SHA-256 del archivo. npm audit y pip-audit informaron cero alertas conocidas para los 111 paquetes npm y los 50 paquetes Python de los locks el 26 de noviembre de 2026. [CycloneDX](https://cyclonedx.org/specification/overview/) · [SBOM](sbom.cdx.json)

Para regenerar en PowerShell desde una instalación con dependencias fijadas:

```powershell
Push-Location frontend
try { npm.cmd sbom --package-lock-only --sbom-format cyclonedx > ../.runtime/npm-sbom.json }
finally { Pop-Location }
./backend/.venv/Scripts/python.exe ./scripts/Generate-ReleaseSBOM.py .runtime/npm-sbom.json docs/security/sbom.cdx.json
```

El inventario npm incluye entradas de plataforma y desarrollo declaradas por el lock. El de Python incluye los pins de Windows aplicables. Se excluyen cachés, herramientas contingentes de auditoría, fuentes instaladas a nivel de sistema, archivos de prueba ajenos y servicios externos. npm fija integrity de paquetes. Python fija versiones, con hashes de artefactos pendientes.

El titular autorizó la licencia MIT para el código propio y la documentación. El archivo LICENSE contiene el aviso de copyright autorizado. Las licencias de terceros se aplican a sus respectivos componentes. Imágenes de funcionamiento reproducen datos sintéticos. Las bibliotecas instaladas y el binario portable no forman parte del ZIP fuente. [Código original](../../LICENSE) · [MIT](https://spdx.org/licenses/MIT.html)

n8n conserva OPTIONAL_N8N NOT_VALIDATED. Su licencia comunitaria limita el uso y la distribución. El proyecto no lo instala ni lo distribuye. La compatibilidad comercial corresponde a los permisos y licencias aplicables a la forma de uso. [Repositorio de licencias n8n](https://github.com/n8n-io/n8n/blob/master/LICENSE.md)
