# Local LLM command smoke test

Date: December 7, 2026. Host: Windows Ollama. Model: `llama3:latest` (8B, Q4_0, text completion). Endpoint: `http://127.0.0.1:11434/v1/chat/completions`. Drone backend: CrazyTask deterministic mock.

Commands were sent through `python -m crazytask.operator_console --simulator mock` with the planner URL, model, and `chat` format configured in the environment.

| Operator input | LLM proposal / controller outcome |
| --- | --- |
| `take off to 0.5 meters` | Takeoff proposed; controller reported execution at 0.5 m. |
| `move right by 0.4 meters` | Waypoint proposed; controller reported reaching it. |
| `status` | Direct mock telemetry: `(0.4, 0.0, 0.5)` m, airborne. |
| `exit` | Console terminated; the recovery path was covered separately by a passing automated mock test. |

The model also returned valid JSON for a separate single takeoff request. The 18 software tests passed after these code changes. This evidence verifies text command interpretation, provider transport, local action checks, and mock dispatch. It does not verify a stable CrazySim flight, image perception, or visual mission completion.
