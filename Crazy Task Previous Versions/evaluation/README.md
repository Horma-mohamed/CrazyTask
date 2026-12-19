# Evaluation

`run_trials.py` and `summarize_results.py` provide an initial deterministic mock
scenario runner and metric aggregation. The mock providers are useful for harness
development but their deterministic results must not be reported as cloud-agent
performance.

Planned output: one JSONL record per run in `../results/`, including scenario ID,
provider/model version, run status, action count, duration, and recovery events.

## Jevol-0.6B offline probe

`jevol_probe.py` evaluates a real, UAV-trained model on saved CrazyTask camera
frames. It does not launch CrazySim or send flight commands. The Jevol source and
checkpoint live in the ignored `.cache/` directory; see the [Jevol repository](https://github.com/RacineAIOS/jevol)
and [model release](https://huggingface.co/racineai/Jevol-0.6B) for their license
and installation instructions. With those files at `.cache/jevol` and
`.cache/jevol-checkpoint`, run from the project root:

```powershell
python evaluation/jevol_probe.py
python evaluation/jevol_probe.py --image results/smolvlm-scene-frame.jpg --mission "Fly forward toward the white cross on the dark panel." --output results/jevol-cross-probe.json
```

The probe uses Jevol's supported PyTorch CPU test backend, loads the model once,
reports each decision's elapsed time and command, and saves complete probabilities
to JSON. On the current Windows CPU, two CrazyTask frames took 11.75 and 8.22 s
per decision and both produced a zero-forward-speed command when asked to find
and approach the first-aid kit. A more explicit white-cross prompt produced a
0.75 m/s forward command in 9.52 s. Jevol's own street example produced a
2.44 m/s forward command in 9.07 s. These are single-image observations, not
flight success results. The current CPU latency is far above Jevol's intended
0.4 s decision interval, so a live flight requires a faster runtime and a
command adapter with independent flight control.

## Model-generated target descriptions

`jevol_description_probe.py` asks a local Qwen model to generate appearance
hypotheses from the user's task **without a camera image**, then gives each
hypothesis to Jevol alongside the same task and saved frames. The target name,
task, and images are command-line inputs rather than object-specific rules in
the harness. `description_perception_probe.py` compares name-only and generated
description prompts on SmolVLM with both target-present and target-absent frames.

```powershell
python evaluation/jevol_description_probe.py --target medkit --task "Find the medkit and approach it, then stop." --image results/smolvlm-scene-frame.jpg --image results/medkit-left-start.jpg --image results/camera-frame.jpg
python evaluation/description_perception_probe.py --target medkit --descriptions results/jevol-description-probe.json --positive-image results/smolvlm-scene-frame.jpg --positive-image results/medkit-left-start.jpg --negative-image results/camera-frame.jpg
```

In the first saved-frame trial, Qwen generated four hypotheses in 63 s. Its
descriptions mostly assumed red markings and added unsupported scene details;
the actual simulated target is a dark panel with a white cross. On the centered
target frame, Jevol held position with the original instruction and three of
the four descriptions. One description caused a 0.675 m/s forward suggestion
with a right turn, which is not evidence of correct target localization. A
second Qwen prompt removed invented surroundings but produced implausible
object variants, and Jevol still held on the centered frame.

For SmolVLM, the generated descriptions changed the centered target frame from
`visible=false` to `visible=true`, but its evidence copied an inaccurate
description. More seriously, it also returned `visible=true` for the frame
without a medkit. One name-only response on that frame was incomplete JSON.
These are a few exploratory frame tests, not a success-rate estimate. Generated
descriptions may be useful as search hypotheses, but these results do not
support using them alone to confirm a target or authorize movement. A future
closed-loop test needs image-grounded localization and a negative check before
the harness treats a hypothesis as an observed object.
