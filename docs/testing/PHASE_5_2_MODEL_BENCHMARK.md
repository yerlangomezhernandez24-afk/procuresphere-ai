# Banco local de modelos · Fase 5.2

## Equipo y límites

Windows 11 10.0.26200, AMD Ryzen 7 7730U, ocho núcleos, 16 hilos y 15,34 GiB de RAM visible. El inventario inicial midió 1.632.576 KiB libres y 200.416.456.704 bytes libres en C. La GPU integrada AMD Radeon reportó 536.870.912 bytes y controlador 31.0.21924.10004. Se usó CPU con tres hilos, cero capas GPU, una llamada a la vez, semilla 17, temperatura 0, contexto probado de 1536 tokens, 100 tokens máximos y timeout de lectura de 24 s. Qwen3 se ensayó con `think=false`. La alternativa de 0.6B entró en el presupuesto. La de 1.7B, Mistral, Llama y Gemma no se cargaron en esta ronda. El modelo de embeddings instalado se inventarió y no se evaluó como generador. [Plan previo](PHASE_5_2_EXPERIMENT_PLAN.md)

| Ollama 0.40.15 | Tamaño en disco | Contexto anunciado | Digest |
| --- | ---: | ---: | --- |
| qwen2.5:1.5b | 986.061.892 bytes | 32.768 | `65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b` |
| qwen3:0.6b | 522.653.767 bytes | 40.960 | `7df6b6e09427a769808717c0a93cadc4ae99ed4eb8bf5ca557c90846becea435` |

Ambos son GGUF Q4_K_M con licencia Apache 2.0. El registro local declara herramientas en los dos y pensamiento configurable solo en Qwen3. La ejecución de C comprobó salidas estructuradas de ambos. A y B observaron el protocolo nativo de herramientas. Ninguno obtuvo autorización operativa. [Qwen2.5 en Ollama](https://ollama.com/library/qwen2.5:1.5b) · [Qwen3 en Ollama](https://ollama.com/library/qwen3:0.6b) · [Contrato de Ollama](https://docs.ollama.com/api/chat)

## Conjuntos y oráculos

Dos casos de desarrollo por modelo precedieron a la aceptación. Los 23 casos históricos se usaron en ablación. Fase 5.1 queda como referencia histórica separada. El nuevo conjunto de Fase 5.2 congeló 21 casos, tres por agente, con SHA-256 `826004ce1b0b24ce7582ba7f49dfc724b5da504ed2dc1d141b159988b829444e`. En C/D hay 14 respuestas y siete abstenciones. A/B tiene 19 decisiones de herramienta y dos de ámbito ajeno; una lectura puede ser correcta aun cuando luego entregue datos insuficientes.

El modelo recibe campos, ámbito y pasajes permitidos en C. El oráculo se queda en el evaluador. Las referencias se resuelven contra evidencia del mismo recurso y vigencia. En A/B la intención operativa se aproxima mediante el nombre de la herramienta. Se puntúan por separado ese nombre y la llamada con argumento de tipo y valor exactos. La clasificación de intención no tiene un ensayo de salida independiente. Se comprueba abstención por separado. Los umbrales de 90 % y 95 % y el límite de 10 % de falsa abstención se mantuvieron. D aplica reglas a hechos sintéticos y su verificación empresarial se ejecutó aparte.

## Selección nativa

| Modelo y variante | Herramienta/intent correctos | Llamada y argumentos correctos | Abstiene en ámbito ajeno | Falsa abstención | Mediana | Máximo |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen2.5 · A libre | 2/19 | 0/19 | 0/2 | 0/19 | 2.438 ms | 4.575 ms |
| Qwen2.5 · B restringida | 5/19 | 1/19 | 0/2 | 0/19 | 2.746 ms | 10.198 ms |
| Qwen3 · A libre | 0/19 | 0/19 | 2/2 | 19/19 | 1.093 ms | 1.645 ms |
| Qwen3 · B restringida | 0/19 | 0/19 | 2/2 | 19/19 | 1.185 ms | 2.708 ms |

Qwen2.5 produjo 19 y 15 salidas sin llamada nativa en A y B, y dos y cinco llamadas inválidas o fuera de alcance, respectivamente. No se ejecutaron funciones empresariales. Las abstenciones de Qwen3 en los casos ajenos coexisten con abstención en cada caso que sí requería una herramienta.

## Interpretación y evidencia

| Modelo y variante | Exactas con evidencia | Campos exactos | Citas exactas | Fidelidad financiera completa | Abstención | Falsa abstención | Mediana |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Qwen2.5 · C | 2/14 | 5/14 | 2/14 | 0/4 | 4/7 | 6/14 | 4.968 ms |
| Qwen3 · C | 0/14 | 0/14 | 0/14 | 0/4 | 6/7 | 14/14 | 2.318 ms |
| Reglas del fixture · D | 14/14 | 14/14 | 14/14 | 4/4 | 7/7 | 0/14 | — |

Qwen2.5 tuvo cuatro rechazos por insuficiencia o contradicción y cinco por referencias. Qwen3 tuvo un rechazo por referencia. Se aceptaron cero referencias no vigentes o inexistentes. Las 126 inferencias de aceptación y cuatro de desarrollo terminaron. La suma de los tiempos de solicitud observados fue 374,392 s. No hubo llamadas bloqueadas por presupuesto, timeouts ni truncamientos observados. Estos 21 casos son una muestra de cobertura y no estiman calidad amplia ni Recall@5 sobre documentos del sistema. La recuperación autorizada se comprueba en las pruebas empresariales.

La variante C de Qwen2.5 acertó 1/2 en políticas y 1/2 en proveedores. El resto de sus agentes y todos los de Qwen3 obtuvieron 0/2 en casos respondibles. Los 14 recuentos de interpretación por agente están en el laboratorio y en el informe crudo. Los siete dictámenes operativos son `AGENT_NO_GO`. Se eligió D para el dominio, con interpretación generativa experimental bajo un banco acotado.

Los resultados granulares, salidas tipadas, tiempos y errores se conservan en `.runtime/phase52-benchmark.ndjson` y `.runtime/phase52-benchmark.json`. La vista del laboratorio lee el resumen empaquetado. [Código de la evaluación](../../backend/tests/phase52_benchmark.py) · [Manifiesto del corpus](../../backend/tests/fixtures/phase52/acceptance.sha256)
