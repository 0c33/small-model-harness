"""Minimal OpenAI-compatible client. Standard library only."""
import json
import os
from urllib import error, request


class ModelError(Exception):
    pass


class ChatClient:
    """The server must enforce `response_format` JSON schemas (llama.cpp does)."""

    def __init__(self, url=None, model=None, api_key=None, timeout=60):
        self.url = (url or os.environ.get("HARNESS_URL", "http://127.0.0.1:8080/v1")).rstrip("/")
        self.model = model or os.environ.get("HARNESS_MODEL", "default")
        self.api_key = api_key or os.environ.get("HARNESS_API_KEY")
        self.timeout = timeout

    def __call__(self, messages, schema=None):
        body = {"model": self.model, "messages": messages, "stream": False,
                "temperature": 0 if schema else 0.4, "max_tokens": 300 if schema else 600,
                # Ignored by chat templates that have no thinking mode.
                "chat_template_kwargs": {"enable_thinking": False}}
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "choice", "strict": True, "schema": schema}}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        req = request.Request(self.url + "/chat/completions", json.dumps(body).encode(), headers)
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                content = json.load(response)["choices"][0]["message"]["content"]
        except error.HTTPError as exc:
            raise ModelError(f"The model server returned HTTP {exc.code}.") from exc
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise ModelError("The model server did not return a usable reply.") from exc
        if not isinstance(content, str) or not content.strip():
            raise ModelError("The model returned an empty reply.")
        return content.strip()
