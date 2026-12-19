# SmolVLM perception → Qwen planning probe — 2026-12-13

No flight or simulator process ran. Both already installed Ollama models were
loaded at once: SmolVLM2 500M (568 MB reported by `ollama ps`) and
`qwen3-vl:2b-instruct` (1.8 GB reported). Calls remained sequential.

## Perception

On a recorded MedKit frame, a short free-form SmolVLM scene report mentioned
the white cross but invented a tripod. On an empty frame, it correctly listed
no objects but invented scene details. A target-conditioned report then marked
the MedKit visible in **both** the real MedKit frame and the empty frame; its
positive-frame description also invented a person treating a wound. These are
single-frame probes, not an accuracy rate. Target-conditioned response times
were 5.5 s and 2.2 s after loading.

The existing deterministic white-cross image check returned a bearing for the
MedKit frame and `None` for the empty frame. This check is MedKit-specific;
arbitrary targets need their own grounding or verification mechanism.

## Planning

An initial few-shot Qwen prompt improved search and capability decisions but
mistakenly asked for a radius when the request already specified 0.5 m. A
revised prompt that explicitly extracts a numeric radius before action
selection returned the expected action in these five small examples:

| Goal / scene fact | Qwen output | Warm latency |
| --- | --- | ---: |
| Find and inspect visible first-aid kit | `approach` | First Qwen call 12.1 s |
| Find red bottle, no target visible | `scan` | 3.4 s |
| Fly circle of radius 0.5 m | `follow_circle`, 0.5 m | 3.4 s |
| Pick up heavy box, no gripper | `unsupported` | 3.3 s |
| Fly circle, radius omitted | `clarify` | 3.2 s |

The first Qwen call used a longer prompt and took 8.8 s for prompt evaluation;
subsequent calls had shorter prompt-evaluation times. The five cases are
handpicked prompt-development examples and do not establish generalization.
Earlier prompt variants produced wrong and internally inconsistent action
choices on some of the same tasks.

## Implication

The hybrid is feasible in response time for **occasional high-level planning**:
SmolVLM can process images far faster than Qwen vision on this CPU. It is not
ready for unrestricted flight. SmolVLM's scene reports can hallucinate or
falsely confirm an object, and Qwen can choose a wrong skill when the prompt or
schema changes. A grounded target check, uncertainty handling, skill-specific
parameter validation, and a broader held-out mission benchmark should precede
live integration. Low-level flight stabilization remains independent of both
models, and the existing intermittent simulator control failure is unresolved.

Raw no-flight outputs: `results/hybrid-probe.json` and
`results/hybrid-refine.json` (local, ignored by Git).
