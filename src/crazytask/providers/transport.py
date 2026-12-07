"""Translate our role contracts into generic HTTP or chat-completions requests.

Both roles can use separate cloud endpoints or a local Ollama server. Validation
of the resulting scene/action remains in the role provider and local safety gate.
"""

import json
from urllib.request import Request, urlopen


def request_json(endpoint, api_key, body, timeout, api_format="generic"):
    """Send one bounded request and return a JSON object, without logging secrets."""
    if api_format == "chat":
        # Keep the camera bytes in an image part so a vision model can see them.
        context = dict(body)
        instructions = context.pop("instructions")
        model = context.pop("model")
        frame = context.pop("image_data_uri", None)
        content = [{"type": "text", "text": json.dumps(context)}]
        if frame:
            content.append({"type": "image_url", "image_url": {"url": frame}})
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": instructions + " Return one JSON object."},
                {"role": "user", "content": content},
            ],
            "response_format": {"type": "json_object"},
            "stream": False,
        }
    elif api_format != "generic":
        raise ValueError("API format must be generic or chat")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = Request(endpoint, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.load(response)
        if api_format == "chat":
            result = json.loads(result["choices"][0]["message"]["content"])
        if not isinstance(result, dict):
            raise ValueError("Expected a JSON object")
        return result
    except Exception as exc:
        raise RuntimeError(f"Model request failed ({type(exc).__name__})") from exc
