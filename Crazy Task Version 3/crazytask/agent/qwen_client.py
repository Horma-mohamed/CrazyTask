"""Local implementations of the original UAV search model calls."""
import json
import os
import subprocess
import shutil
from urllib.request import Request, urlopen

MODEL = os.getenv("UAV_MODEL", "qwen3:1.7b")
URL = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
# COCO names with the two display labels used by yolo_detection.py.
LABELS = """person|bicycle|car|motorcycle|airplane|bus|train|truck|boat|traffic light|fire hydrant|stop sign|parking meter|bench|bird|cat|dog|horse|sheep|cow|elephant|bear|zebra|giraffe|backpack|umbrella|handbag|tie|suitcase|frisbee|skis|snowboard|sports ball|kite|baseball bat|baseball glove|skateboard|surfboard|tennis racket|bottle|wine glass|cup|fork|knife|spoon|bowl|banana|apple|sandwich|orange|broccoli|carrot|hot dog|pizza|donut|cake|chair|couch|potted plant|bed|table|toilet|monitor|laptop|mouse|remote|keyboard|cell phone|microwave|oven|toaster|sink|refrigerator|book|clock|vase|scissors|teddy bear|hair drier|toothbrush|medkit""".split("|")


def _ask(prompt, fields, max_output_tokens=128):
    schema = {"type": "object", "properties": fields, "required": list(fields),
              "additionalProperties": False}
    payload = {"model": MODEL, "messages": [{"role": "user", "content": prompt}],
               "stream": False, "think": False, "format": schema,
               "options": {"temperature": 0, "num_ctx": 3072, "num_thread": 3,
                           "num_predict": max_output_tokens}}
    req = Request(URL + "/api/chat", data=json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json"})
    # WSL NAT has a different loopback interface from the Windows Ollama server.
    # Windows curl uses the host loopback without exposing Ollama to the LAN.
    if os.getenv("UAV_WINDOWS_OLLAMA") == "1" and shutil.which("curl.exe"):
        response = subprocess.run(
            ["curl.exe", "-fsS", "--max-time", "60", "-H", "Content-Type: application/json",
             "--data-binary", "@-", req.full_url], input=req.data, capture_output=True,
            timeout=65, check=True)
        result = json.loads(response.stdout)
    else:
        with urlopen(req, timeout=60) as response:
            result = json.load(response)
    answer = json.loads(result["message"]["content"])
    if not isinstance(answer, dict) or set(answer) != set(fields):
        raise ValueError("Invalid Ollama response")
    return answer


def define_target_object(input_description):
    answer = _ask(
        "Extract the object being sought. Use its exact detector name or unsupported. "
        "Never substitute a related object. Give up to three nearby helper objects. "
        "Detector labels: " + ", ".join(LABELS) + ". Request: " + input_description,
        {"target": {"enum": LABELS + ["unsupported"]},
         "helpers": {"type": "array", "maxItems": 3, "items": {"enum": LABELS}}})
    if answer["target"] not in LABELS:
        raise ValueError("Target unsupported by this detector")
    return answer["target"], answer["helpers"]


def _xyz(point):
    return [float(component) for component in point]


def decide_movement(objects_dict, target_description):
    # Let the LLM select an observed instance. Return its original DBSCAN
    # centroid to the existing search function, avoiding coordinate transcription.
    candidates = [(label, point) for label, points in objects_dict.items() for point in points]
    if not candidates:
        return False, "", [], "No object clusters available"
    labels = list(dict.fromkeys(name for name, _ in candidates))
    try:
        # For unique classes the label alone identifies the measured point.
        # Keep spatial context for distinguishing instances with the same label.
        unique = len(labels) == len(candidates)
        choices = {name if unique else f"{name} #{i}": (name, _xyz(point))
                   for i, (name, point) in enumerate(candidates)}
        context = labels if unique else {key: pair[1] for key, pair in choices.items()}
        answer = _ask(
            "Select the observed object most likely to be near the missing item. "
            "Only strong links. Choose none if unrelated. Request: "
            + target_description + " Observed: " + json.dumps(context),
            {"object": {"enum": [*choices, "none"]}})
        selection = answer["object"]
        print("Semantic search:", selection, flush=True)
        if selection in choices:
            label, xyz = choices[selection]
            return True, label, xyz, "Selected observed object: " + selection
        return False, "", [], "No association selected"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        print("Local reasoning unavailable:", error, flush=True)
        return False, "", [], str(error)


def describe_space(objects_dict):
    observations = {name: list(map(_xyz, points)) for name, points in objects_dict.items()}
    return _ask("Briefly describe the mapped room using these objects and positions: "
                + json.dumps(observations), {"description": {"type": "string"}})["description"]


def choose_region(regions, task, helpers):
    if not regions:
        return None
    summary = {key: list(dict.fromkeys(name for name, _ in members))
               for key, members in regions.items()}
    print(f"Region candidates: {json.dumps(summary)}; task helpers: {helpers}", flush=True)
    try:
        choice = _ask(
            "Choose one region worth inspecting for the user's target. Each region lists "
            "landmarks observed close together. A directly related landmark is stronger "
            "evidence than a common nearby object. Use the possible helper labels as hints. "
            "Use none if there is no plausible region. Pick a focus label present in your chosen region. "
            f"Task: {task}. Possible helpers: {helpers}. Regions: {json.dumps(summary)}",
            {"region": {"enum": [*regions, "none"]},
             "focus": {"enum": sorted({name for names in summary.values() for name in names}) + ["none"]}},
        )
        print(f"Region decision: {json.dumps(choice)}", flush=True)
        members = regions.get(choice["region"])
        if members:
            return choice["region"], next(
                (point for name, point in members if name == choice["focus"]), members[0][1])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as err:
        print(f"Region reasoning failed: {err}", flush=True)
    return None
