"""Ollama backend (native /api/chat endpoint)."""

import json
import time

import httpx

from .. import lookup_tools
from ..budget import Usage
from .model_profile import ollama_thinking, resolve_profile
from .base import (
    UPDATE_TRAINING_PLAN_PARAMETERS,
    SAVE_MEMORY_CATEGORIES,
    SAVE_MEMORY_TIMING_PROPERTIES,
    SAVE_MEMORY_DESCRIPTION,
    UPDATE_PROFILE_DESCRIPTION,
    UPDATE_PROFILE_OPS,
    UPDATE_TRAINING_PLAN_DESCRIPTION,
    update_profile_fields,
    BaseBackend,
)

DEFAULT_HOST = "http://localhost:11434"

# Ollama uses the OpenAI function-calling schema
SAVE_MEMORY_TOOL = {
    "type": "function",
    "function": {
        "name": "save_memory",
        "description": SAVE_MEMORY_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                **SAVE_MEMORY_TIMING_PROPERTIES,
                "category": {
                    "type": "string",
                    "enum": SAVE_MEMORY_CATEGORIES,
                    "description": "Category of the memory",
                },
                "content": {
                    "type": "string",
                    "description": "The fact to remember, as a clear concise statement",
                },
            },
            "required": ["category", "content"],
        },
    },
}

UPDATE_PROFILE_TOOL = {
    "type": "function",
    "function": {
        "name": "update_profile",
        "description": UPDATE_PROFILE_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "field": {"type": "string", "enum": update_profile_fields()},
                "value": {"type": "string"},
                "op": {"type": "string", "enum": UPDATE_PROFILE_OPS},
            },
            "required": ["field", "value"],
        },
    },
}

UPDATE_TRAINING_PLAN_TOOL = {
    "type": "function",
    "function": {
        "name": "update_training_plan",
        "description": UPDATE_TRAINING_PLAN_DESCRIPTION,
        "parameters": UPDATE_TRAINING_PLAN_PARAMETERS,
    },
}

READ_TOOLS = [
    {
        "type": "function",
        "function": {"name": t.name, "description": t.description, "parameters": t.parameters},
    }
    for t in lookup_tools.READ_TOOLS
]


def ollama_usage(chunk) -> Usage:
    """Normalize the counts on Ollama's final chunk. Cache and reasoning are not reported."""
    chunk = chunk if isinstance(chunk, dict) else {}
    return Usage.of(
        input_total=chunk.get("prompt_eval_count"), output_total=chunk.get("eval_count")
    )


class OllamaBackend(BaseBackend):
    _model_cache: dict = {"models": None, "ts": 0.0}
    _MODEL_CACHE_TTL: int = 300

    @classmethod
    def fetch_models(cls, host: str) -> list[dict]:
        """Fetch available models from the Ollama API, with a 5-minute cache."""
        host = host.rstrip("/")
        now = time.monotonic()
        if (
            cls._model_cache["models"] is not None
            and now - cls._model_cache["ts"] < cls._MODEL_CACHE_TTL
        ):
            return cls._model_cache["models"]
        try:
            resp = httpx.get(f"{host}/api/tags", timeout=3)
            models = [
                {"id": m["name"], "display_name": m["name"]} for m in resp.json().get("models", [])
            ]
        except Exception:
            models = []
        cls._model_cache["models"] = models
        cls._model_cache["ts"] = now
        return models

    def __init__(
        self,
        model: str,
        initial_history: list[dict],
        host: str = DEFAULT_HOST,
    ) -> None:
        self._model = model
        self._host = host.rstrip("/")
        # Ollama uses the same OpenAI-style role/content format as our neutral format,
        # so initial_history requires no conversion.
        self._history: list[dict] = list(initial_history)
        # None = not yet tested; False = model doesn't support tools (e.g. Gemma)
        self._supports_tools: bool | None = None

    @property
    def label(self) -> str:
        return f"ollama:{self._model}"

    @property
    def supports_attachments(self) -> bool:
        return False

    @property
    def prefers_precomputed_brief(self) -> bool:
        return True

    def _fetch_profile(self):
        response = httpx.post(f"{self._host}/api/show", json={"model": self._model}, timeout=5)
        response.raise_for_status()
        return response.json()

    @property
    def profile(self):
        return resolve_profile("ollama", self._model, self._fetch_profile)

    def _thinking_kwargs(self, oneshot=False):
        from ..config import get_settings

        return ollama_thinking(self.profile, "low" if oneshot else get_settings().thinking_effort)

    def _timeout(self):
        """Connect within first_event_s; a stream silent for stream_idle_s is a stall."""
        return httpx.Timeout(self.limits.stream_idle_s, connect=self.limits.first_event_s)

    def stream_turn(self, system, user_input, on_token, attachments=None):
        if attachments:
            raise NotImplementedError("Ollama backend does not support file attachments")
        self._history.append({"role": "user", "content": user_input})
        response_text = ""
        memories_saved: list[tuple[str, str]] = []
        plan_changes: list[dict] = []

        while True:
            plan = self._begin_round(system)
            # Prepend system message each call (Ollama has no separate system param)
            messages = [{"role": "system", "content": system}, *self._history]

            full_content = ""
            tool_calls: list[dict] = []
            finish = None

            body: dict = {
                "model": self._model,
                "messages": messages,
                "stream": True,
                "options": {
                    "num_predict": plan.max_tokens,
                    "num_ctx": self.limits.context_window,
                },
            }
            body.update(self._thinking_kwargs())
            # Ollama has no tool_choice: the reply round simply leaves the tools out.
            if plan.kind == "tool" and self._supports_tools is not False:
                body["tools"] = self._tool_definitions()

            provider_usage = Usage()
            for _ in range(2):  # the second pass is the retry without tools
                retry_without_tools = False
                with httpx.Client(timeout=self._timeout()) as client:
                    self._attach_cancellable_transport(client)
                    with self._transport_stream(
                        lambda: client.stream("POST", f"{self._host}/api/chat", json=body),
                        validate=lambda response: (
                            response.raise_for_status()
                            if response.status_code == 429 or response.status_code >= 500
                            else None
                        ),
                    ) as resp:
                        if resp.status_code == 400 and "tools" in body:
                            # Model doesn't support tool calling (e.g. Gemma) — retry without
                            self._supports_tools = False
                            retry_without_tools = True
                        else:
                            resp.raise_for_status()
                            for line in resp.iter_lines():
                                self._on_event()
                                if not line:
                                    continue
                                chunk = json.loads(line)
                                msg = chunk.get("message", {})

                                text = msg.get("content", "")
                                if text:
                                    on_token(text)
                                    full_content += text
                                    response_text += text

                                # Tool calls typically arrive in the final chunk
                                if msg.get("tool_calls"):
                                    tool_calls = msg["tool_calls"]

                                if chunk.get("done"):
                                    provider_usage = ollama_usage(chunk)
                                    finish = chunk.get("done_reason")
                                    break
                if not retry_without_tools:
                    break
                body.pop("tools")

            self._history.append(
                {"role": "assistant", "content": full_content, "tool_calls": tool_calls}
            )

            for tc in tool_calls:
                self._budget.output(tc.get("function", {}))
            self._budget.usage(provider_usage)
            if not self._end_round(plan, cut_off=finish == "length", calls=len(tool_calls)):
                break

            # Execute tool calls and add results to history
            for tc in tool_calls:
                fn = tc.get("function", {})
                args = fn.get("arguments", {})
                result = self._run_call(
                    fn.get("name"),
                    args if isinstance(args, dict) else None,
                    memories_saved,
                    plan_changes,
                )
                self._history.append({"role": "tool", "content": result})

        return response_text, memories_saved, plan_changes

    def _stateless_turn(self, system, user_input, on_token):
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_input},
        ]
        body = {
            "model": self._model,
            "messages": messages,
            "stream": True,
            **self._thinking_kwargs(oneshot=True),
        }
        response_text = ""
        usage = None
        with httpx.Client(timeout=120) as client:
            with client.stream("POST", f"{self._host}/api/chat", json=body) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    text = chunk.get("message", {}).get("content", "")
                    if text:
                        on_token(text)
                        response_text += text
                    if chunk.get("done"):
                        usage = ollama_usage(chunk)
                        break
        return response_text, usage
