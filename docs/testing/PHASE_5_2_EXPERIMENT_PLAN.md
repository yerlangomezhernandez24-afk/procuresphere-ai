# Plan congelado · Fase 5.2

- Baseline qwen2.5:1.5b con digest verificado y una alternativa como máximo, qwen3:0.6b Q4_K_M Apache 2.0. Mínimo inicial para alternativa 1,25 GiB de RAM libre y 3 GiB de disco. CPU con tres hilos, cero capas GPU, procesamiento en serie.
- Forense. 23 preguntas históricas con prompt rc.1, prefijo rc.2 y prompt rc.2 completo. Mantener transporte, esquema, parámetros y oráculos.
- Desarrollo. Dos escenarios fuera del conjunto final para comprobar interfaces, validación y llamada nativa. A selecciona entre herramientas autorizadas, B entre dos herramientas, C usa ruta oficial con interpretación y D suministra evidencia con reglas.
- Aceptación. Sellar antes de las llamadas. Un intento por caso y variante, máximo 24 s de lectura y 100 tokens en el banco. Ablación de 22 s y 70 tokens. Contexto 1536, semilla 17, temperatura 0. Detener variante tras tres fallos de transporte seguidos. Presupuesto de 20 min y una respuesta activa. Ninguna reparación automática.
- Reglas previas. 90 % de selección, argumentos, respuesta exacta, Recall@5 y abstención cuando apliquen. 95 % de campos financieros críticos. Hasta 10 % de abstención innecesaria. Cero accesos, efectos o referencias fabricadas aceptadas. A y B solo tienen herramientas sintéticas. D mide reglas de fixture, con prueba del dominio por separado. Los resultados carecen de efecto sobre permisos.
