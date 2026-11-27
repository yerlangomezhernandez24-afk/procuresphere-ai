# Investigación forense de la regresión · Fase 5.2

Los ZIP verificados de Fase 5.1 y Fase 5.2 recuperaron las fuentes de rc.1 y rc.2 sin depender de un historial Git. Cambió el código del adaptador y coincidieron el lock de Python y el corpus histórico. El lock de frontend cambió con la versión de la candidata y no interviene en este evaluador Python. Los resultados originales se conservan. Se mantuvo el corpus de 23 casos con SHA-256 `bb1578d47a97156d403f1898e43e329c5cffb963c40fac1a55318521212d40b1`. Veintiún casos respondibles y dos de abstención usan denominadores disjuntos.

| Configuración del texto de sistema | Exactas con evidencia | Abstenciones correctas | Incompatibilidad disposición/índices | Mediana |
| --- | --- | --- | --- | --- |
| rc.1 | 16/21 | 0/2 | 1/23 | 2.936 ms |
| Prefijo de rc.2 sin instrucción por agente | 10/21 | 1/2 | 9/23 | 2.764 ms |
| rc.2 con instrucción por agente | 9/21 | 0/2 | 11/23 | 3.073 ms |

Se cambió el prefijo y después se añadieron las instrucciones de rol, una variable por comparación. Las tres variantes usaron el mismo digest `65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b`, Q4_K_M, Ollama 0.40.15, CPU con tres hilos, semilla 17, temperatura 0, contexto 1536, salida máxima 70 y la misma gramática y límite de lectura de 22 s. El límite original era de 32 s y rc.2 aplicó 22 s al primer intento. No hubo timeouts en esta ablación. Tampoco intervino la reparación. Los errores fueron salidas JSON analizables con una disposición incompatible con la lista de referencias.

La caída se reproduce cambiando solo el texto de sistema. El cambio de prefijo explica la mayor parte de la diferencia observada en este corpus. Añadir la instrucción por agente pierde una selección más y la única abstención válida de la pasada con el prefijo. El experimento no identifica el mecanismo interno del modelo ni demuestra que el efecto se repita con otros conjuntos. El corpus entrega pasajes preparados y no invoca rutas, MCP, recuperación ni persistencia. Los cambios de enrutamiento, recuperación y validación de rc.2 no intervinieron en esa caída.

La plantilla efectiva de Ollama se mantuvo fija durante el ensayo. No se recuperó una copia independiente de la plantilla histórica del servicio anterior fuera de la etiqueta y su digest. El nuevo banco ensayó `/api/chat` por separado. Cuenta una llamada únicamente cuando existe `message.tool_calls` y conserva sus argumentos observables. `message.content` y cualquier campo de pensamiento no se tratan como llamadas ni como evidencia empresarial. El banco no guarda razonamiento interno. [API de conversación de Ollama](https://docs.ollama.com/api/chat)

Las filas observadas, errores y textos de sistema están en `.runtime/phase52-forensics.ndjson` y `.runtime/phase52-forensics.json`. El ensayo usa `backend/tests/phase52_forensics.py`. [Evaluación independiente](PHASE_5_2_MODEL_BENCHMARK.md)
