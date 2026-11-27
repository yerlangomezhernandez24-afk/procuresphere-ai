# Publication license inventory

The owner authorized the MIT license for the repository's original code and documentation. LICENSE carries the authorized notice for © 2026 Yerlan Daniel Gómez Hernández. Independently licensed components are covered by the notices below. [Code terms](../../LICENSE) · [MIT text](https://spdx.org/licenses/MIT.html)

| Item | Treatment in this source distribution |
| --- | --- |
| Python and npm libraries | Locked dependencies are downloaded separately. Their declared licenses and dependencies are recorded in the SBOM. |
| PostgreSQL and SQLite | PostgreSQL portable is acquired separately with a verified digest. The sandbox uses SQLite supplied by Python. |
| Lucide and Inter | The UI uses installed Lucide icons and Inter from Fontsource. The source bundle has no standalone icon library or font binaries. App screenshots show rendered application views. |
| pypdf, ElementTree and MCP | Document and read-only MCP dependencies are installed from the Python lock. Fixture documents are synthetic. |
| Ollama, Qwen and n8n | Separate optional components. No model weights, runtimes or workflow platform distribution are included. n8n remains unvalidated. |

The inventory identifies other components as separately licensed. [Third-party notices](../../THIRD_PARTY_NOTICES.md) · [SBOM](sbom.cdx.json) · [Lucide licenses](https://lucide.dev/license) · [Inter OFL](https://github.com/rsms/inter/blob/master/LICENSE.txt) · [MCP Python SDK license](https://github.com/modelcontextprotocol/python-sdk/blob/main/LICENSE) · [Qwen2.5 1.5B terms](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct/blob/main/LICENSE) · [n8n license](https://github.com/n8n-io/n8n/blob/master/LICENSE.md)
