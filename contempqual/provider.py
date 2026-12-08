"""OpenAI-compatible inference supporting a remote API or a local llama-server."""

import json
import os
import urllib.error
import urllib.request


class ModelError(Exception):
    pass


class Model:
    def __init__(self):
        self.base = os.getenv("CQ_MODEL_URL", "https://api.openai.com/v1").rstrip("/")
        self.name = os.getenv("CQ_MODEL", "gpt-6-astra")
        self.key = (
            os.getenv("OPENAI_API_KEY")
            if self.base == "https://api.openai.com/v1"
            else os.getenv("CQ_MODEL_KEY")
        )
        self.ready = bool(self.key or os.getenv("CQ_MODEL_URL"))

    def call(self, name, messages, schema, limit=1050):
        if not self.ready:
            raise ModelError("Configure a model provider to start a live session.")
        payload = {
            "model": self.name,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema},
            },
        }
        if self.name == "gpt-6-astra":
            # The completion limit includes both reasoning tokens and the JSON answer.
            payload.update(reasoning_effort="low", max_completion_tokens=limit + 3072)
        else:
            payload.update(temperature=0.2, max_tokens=limit)
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        req = urllib.request.Request(self.base + "/chat/completions", json.dumps(payload).encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=300) as response:
                data = json.load(response)
        except urllib.error.HTTPError as exc:
            raise ModelError(
                f"The model provider returned HTTP {exc.code}. Check the model configuration and corpus size."
            ) from exc
        except (OSError, ValueError) as exc:
            raise ModelError("The model provider is unreachable or its response could not be read.") from exc
        try:
            content = json.loads(data["choices"][0]["message"]["content"])
            if not isinstance(content, dict):
                raise ValueError()
            return content, {"model": data.get("model", self.name), "usage": data.get("usage", {})}
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ModelError("The model returned incomplete structured output.") from exc
