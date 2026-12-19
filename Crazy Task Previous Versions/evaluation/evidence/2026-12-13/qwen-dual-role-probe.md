# Qwen dual-role feasibility probe — 2026-12-13

Model: locally installed `qwen3-vl:2b-instruct`, called through Windows Ollama
`/api/chat`. No simulator was running. Ollama reported 1.8 GB loaded, 100% CPU,
2048-token context. Requests were sequential and used short, structured outputs.
The camera frames came from earlier CrazySim recordings.

| Call | Result | Wall time |
| --- | --- | ---: |
| Cold text plan: circle of radius 0.5 m | Correct `follow_circle`, 0.5 | 15.3 s (10.4 s loading) |
| Warm image: 324×244 MedKit frame | Correct `visible: true` | 102.7 s |
| Warm image: resized 160×120 MedKit frame | Correct `visible: true` | 139.2 s; a canceled earlier request may have added queue time |
| Warm text plan: circle of radius 0.5 m | Correct `follow_circle`, 0.5 | 4.2 s |
| Warm text plan: circle without radius | Correct `ask_user` | 3.3 s |
| Text plan: pick up a box, no gripper | Incorrect `follow_circle`, radius 0 | 4.5 s |
| Text plan: find red bottle, scan skill available | Incorrect `follow_circle`, radius 0 | 7.5 s |
| Plain-language capability question: pick up box | Correctly answered no | 4.7 s |
| Simplified structured choice: find bottle / pick up box | `scan` for both; pickup answer wrong | 2.5 / 2.4 s |
| Two-stage JSON feasibility prompt | Rejected pickup, but marked bottle search infeasible while proposing scan | 3.9 / 1.8 s |

Conclusion: the same installed Qwen model can serve both API roles sequentially,
but a full camera frame requires about 100 s of CPU inference in this probe.
It is not suitable for frequent visual updates in the current flight loop.
Text planning latency is more manageable after loading, but these examples
show that valid JSON is not sufficient evidence of valid planning. A capability
gate, action validation, and a broader task benchmark are required before
granting this model planning authority.

This was a small, no-flight probe, not a task success-rate study. The second
image call may have experienced extra queue delay after another call was
canceled. Running CrazySim concurrently could further change latency.
