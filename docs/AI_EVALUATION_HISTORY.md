# Generative AI evaluation and decision

All seven generative agents remain `NO_GO` for operational use. Document extraction, authorized evidence retrieval, the local MCP read interface and official reconciliation use deterministic paths. The application can demonstrate procurement, analytics and integration with inference disabled.

## Phase 5.2 results

The historical holdout used 21 synthetic cases. Fourteen expected a grounded response and seven expected abstention. Qwen2.5 1.5B returned 2/14 fully correct grounded responses, 4/7 correct abstentions and 6/14 false abstentions. Qwen3 0.6B returned 0/14 fully correct grounded responses, 6/7 correct abstentions and 14/14 false abstentions. The deterministic fixture baseline reached 14/14 grounded outputs and 7/7 abstentions. Those figures describe this small controlled corpus.

Native tool selection also failed operational acceptance. Restricted Qwen2.5 returned one exact call and argument set in 19 eligible cases. Qwen3 abstained in all 19. The historical 23-case ablation reproduced a decline from 16/21 grounded responses in the initial variant to 9/21 after the system prompt changes. The analysis identified a mismatch between dispositions and evidence references on the corpus. The evidence does not establish a mechanism inside the model.

The original benchmark and forensic analysis preserve the denominators, test configurations and failure modes. The publication bundle contains no model weights. The Phase 7.1 verification exercises the disabled path without repeating model inference. [Historical benchmark](testing/PHASE_5_2_MODEL_BENCHMARK.md) · [Forensic analysis](testing/PHASE_5_2_REGRESSION_FORENSICS.md) · [Capability inventory](product/FINAL_CAPABILITY_MATRIX.md)
