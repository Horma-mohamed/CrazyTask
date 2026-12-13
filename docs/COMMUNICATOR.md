# Object-reference communicator

The communicator runs before flight. A local Qwen model reads the operator's
natural-language task and returns the exact object phrases that the drone must
locate or inspect. The harness searches Wikipedia for each object class and
prepares an `augmented_prompt` containing the unchanged user task and labeled
reference information. No object descriptions are hardcoded in CrazyTask.

For example, `Find the red toolbox and hover beside it` retains **red toolbox**
as the user-described target but searches for the general class **toolbox**.
`Fly in a circle of radius 0.5 meters and land` has no object to look up.

## Try it in Windows PowerShell

Run from the CrazyTask repository with Ollama and `qwen3-vl:2b-instruct` running
locally and internet access available:

```powershell
$env:PYTHONPATH = (Resolve-Path .\src).Path
python -m crazytask.communicator "Find the medkit, inspect it, then return home." --output results/communicator-medkit.json
```

The output contains `targets`, source-linked `references`, `warnings`, and
`augmented_prompt`. The communicator does not open the simulator or execute
the prepared task. It is a separate preflight module ready to connect to the
eventual action model. The current mission CLI still uses its own target
argument and its existing action planner.

## Evidence and limits

Local checks on December 13, 2026 found a first-aid-kit reference for a medkit
task and a toolbox reference for a red-toolbox task. Qwen returned no targets
for a circle-only task after examples and exact-phrase checks were added.
These are a few examples, not evidence that all tasks parse correctly. The
communicator rejects model-suggested targets absent from the user's words and
search hits that do not mention the proposed object class. A lookup may still
be irrelevant, and encyclopedia summaries usually explain an object's purpose
better than its exact appearance.

The reference is labeled as category information. It does not confirm that an
object is visible in the drone's camera. Earlier saved-frame tests found that
unverified appearance descriptions could produce a false target detection, so
the flight loop must verify visual evidence before acting on a reference.

The public endpoints used are documented by
[MediaWiki REST search](https://www.mediawiki.org/wiki/API:REST_API/Reference)
and the [Wikimedia page-summary API](https://www.mediawiki.org/wiki/Wikimedia_REST_API).

## Jevol prompt comparison

`evaluation/jevol_context_probe.py` compares Jevol-0.6B's proposed commands on
the same saved camera frames using the original task, a short alias from the
retrieved page title, and the full `augmented_prompt`:

```powershell
python evaluation/jevol_context_probe.py --prepared results/communicator-medkit.json --include-compact --image results/smolvlm-scene-frame.jpg --image results/medkit-left-start.jpg --image results/camera-frame.jpg --output results/jevol-context-threeway.json
```

On the frame with the medkit left of center, the original task produced a
0.84 rad/s left turn, the short alias produced a 0.73 rad/s left turn, and the
full reference text produced almost no turn (0.02 rad/s). All three prompts
produced zero forward speed on the centered target frame. On the frame without
a visible medkit, all three proposed backward movement. These are single-frame
decisions, not a flight trial. The full encyclopedia passage reduced a useful
turn in this test, so it should not be passed straight to Jevol as a movement
instruction. The short alias preserved the turn but did not demonstrate better
target approach. Source-backed context can still be retained for a separate
reasoning or perception model.
