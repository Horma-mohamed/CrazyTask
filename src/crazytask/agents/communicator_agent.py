"""Prepare a user task with researched object context before flight planning."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import re
from urllib.parse import quote
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class VisualTarget:
    """A target phrase from the user's task and a model-chosen lookup query."""

    mention: str
    search_query: str


@dataclass(frozen=True)
class ObjectReference:
    """An encyclopedia result, kept separate from actual camera observations."""

    target: str
    title: str
    description: str
    summary: str
    url: str
    thumbnail_url: str | None = None


@dataclass(frozen=True)
class PreparedTask:
    original_task: str
    targets: tuple[VisualTarget, ...]
    references: tuple[ObjectReference, ...]
    augmented_prompt: str
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return asdict(self)


def _read_json(url: str, *, payload: dict | None = None, timeout: float = 20.0) -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(url, data=body, headers={
        "Accept": "application/json",
        "User-Agent": "CrazyTask/0.1 (educational object-reference lookup)",
        **({"Content-Type": "application/json"} if body is not None else {}),
    })
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


class QwenTargetExtractor:
    """Use local Qwen once per task to identify visual targets, not flight actions."""

    def __init__(self, model: str = "qwen3-vl:2b-instruct", endpoint: str = "http://127.0.0.1:11434/api/chat",
                 timeout: float = 120.0) -> None:
        self.model, self.endpoint, self.timeout = model, endpoint, timeout

    def extract(self, task: str) -> tuple[VisualTarget, ...]:
        schema = {
            "type": "object",
            "properties": {"targets": {"type": "array", "maxItems": 4, "items": {
                "type": "object", "properties": {
                    "mention": {"type": "string"}, "search_query": {"type": "string"}},
                "required": ["mention", "search_query"], "additionalProperties": False}}},
            "required": ["targets"], "additionalProperties": False,
        }
        # These examples teach the distinction between an object and a flight
        # pattern. They do not prescribe descriptions for any mission target.
        instructions = (
            "Identify physical objects that the user asks a drone to find, inspect, "
            "approach, or orbit. Return each mention as an EXACT phrase copied from "
            "the user task, plus a short common-noun encyclopedia search query. "
            "Do not add objects not written in the task. For a color or size modifier, "
            "keep it in the mention but search for the general object class. "
            "Flight patterns, distances, home, and the drone are not visual targets. "
            "If there is no target object, return an empty targets list. "
            'Examples: "Inspect a blue bicycle" -> {"targets":[{"mention":"blue bicycle",'
            '"search_query":"bicycle"}]}; "Fly a triangle and land" -> {"targets":[]}; '
            '"Orbit the tall lamp" -> {"targets":[{"mention":"tall lamp",'
            '"search_query":"lamp"}]}. '
            f"User task: {task}"
        )
        reply = _read_json(self.endpoint, payload={
            "model": self.model, "messages": [{"role": "user", "content": instructions}],
            "stream": False, "format": schema,
            "options": {"temperature": 0, "num_predict": 180},
        }, timeout=self.timeout)
        try:
            raw = json.loads(reply["message"]["content"])["targets"]
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("Qwen returned an invalid target list") from exc
        if not isinstance(raw, list) or len(raw) > 4:
            raise ValueError("Qwen returned an invalid target list")
        targets = []
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError("Qwen target must be an object")
            mention = item.get("mention", "").strip()
            query = item.get("search_query", "").strip()
            # An exact task span prevents invented placeholders such as
            # "target_1" from triggering unrelated online searches.
            if (not mention or not query or mention.casefold() not in task.casefold()
                    or len(query) > 80 or not re.search(r"[\w]", query)):
                raise ValueError("Qwen proposed a target absent from the user task")
            target = VisualTarget(mention, query)
            if target not in targets:
                targets.append(target)
        return tuple(targets)


class WikipediaReferenceLookup:
    """Fetch short public reference descriptions with a relevance check."""

    def __init__(self, timeout: float = 15.0) -> None:
        self.timeout = timeout

    def lookup(self, target: VisualTarget) -> ObjectReference | None:
        search_url = ("https://en.wikipedia.org/w/rest.php/v1/search/page?q="
                      + quote(target.search_query) + "&limit=5")
        pages = _read_json(search_url, timeout=self.timeout).get("pages", [])
        for page in pages:
            title = page.get("title", "")
            if not isinstance(title, str) or not title:
                continue
            try:
                summary = _read_json("https://en.wikipedia.org/api/rest_v1/page/summary/"
                                     + quote(title.replace(" ", "_")), timeout=self.timeout)
            except OSError:
                continue
            if summary.get("type") == "disambiguation":
                continue
            description = str(summary.get("description") or "")
            extract = str(summary.get("extract") or "")
            # Search rankings alone can be wildly unrelated. Require an object
            # name to occur in the returned title or explanation.
            searchable = f"{title} {description} {extract}".casefold()
            terms = [x for x in re.findall(r"[\w]+", target.search_query.casefold()) if len(x) >= 3]
            if not terms or not all(term in searchable for term in terms):
                continue
            short_summary = extract[:500]
            if len(extract) > 500:
                short_summary = short_summary.rsplit(" ", 1)[0] + "…"
            return ObjectReference(
                target=target.mention, title=title, description=description,
                summary=short_summary,
                url=str((summary.get("content_urls") or {}).get("desktop", {}).get("page")
                        or "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))),
                thumbnail_url=(summary.get("thumbnail") or {}).get("source"),
            )
        return None


class CommunicatorAgent:
    """Assemble source-labeled context while preserving the user's exact task."""

    def __init__(self, extractor: QwenTargetExtractor | None = None,
                 lookup: WikipediaReferenceLookup | None = None) -> None:
        self.extractor = extractor or QwenTargetExtractor()
        self.lookup = lookup or WikipediaReferenceLookup()

    def prepare(self, task: str) -> PreparedTask:
        if not task.strip():
            raise ValueError("User task cannot be empty")
        targets = self.extractor.extract(task)
        references = []
        warnings = []
        for target in targets:
            try:
                reference = self.lookup.lookup(target)
            except (OSError, ValueError, TimeoutError) as exc:
                warnings.append(f"Reference lookup failed for {target.mention}: {exc}")
                continue
            if reference is None:
                warnings.append(f"No relevant reference found for {target.mention}")
            else:
                references.append(reference)
        context = ["Original user task (unchanged):", task]
        if references:
            context += ["", "Online object references (category information, not camera observations):"]
            for item in references:
                context.append(f"- {item.target}: {item.title}. {item.description}. {item.summary} Source: {item.url}")
            context += ["Only the live camera can establish whether a target is present. "
                        "Do not treat a reference image or description as visual confirmation."]
        return PreparedTask(task, targets, tuple(references), "\n".join(context), tuple(warnings))
