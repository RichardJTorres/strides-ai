"""OpenAI ChatGPT backend."""

import json
import time

import openai as _openai

from .. import lookup_tools
from ..budget import Usage
from .model_profile import openai_thinking, resolve_profile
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

DEFAULT_MODEL = "gpt-4o"

# OpenAI function-calling format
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


def openai_usage(usage) -> Usage:
    """Normalize Chat Completions usage; cached and reasoning counts are nested detail objects."""
    prompt_details = getattr(usage, "prompt_tokens_details", None)
    completion_details = getattr(usage, "completion_tokens_details", None)
    return Usage.of(
        input_total=getattr(usage, "prompt_tokens", None),
        cache_read=getattr(prompt_details, "cached_tokens", None),
        output_total=getattr(usage, "completion_tokens", None),
        reasoning=getattr(completion_details, "reasoning_tokens", None),
    )


class OpenAIBackend(BaseBackend):
    _model_cache: dict = {"models": None, "ts": 0.0}
    _MODEL_CACHE_TTL: int = 300

    @classmethod
    def fetch_models(cls, api_key: str) -> list[dict]:
        """Fetch available OpenAI chat models from the API, with a 5-minute cache."""
        if not api_key:
            return []
        now = time.monotonic()
        if (
            cls._model_cache["models"] is not None
            and now - cls._model_cache["ts"] < cls._MODEL_CACHE_TTL
        ):
            return cls._model_cache["models"]
        try:
            client = _openai.OpenAI(api_key=api_key, max_retries=0)
            models = sorted(
                [
                    {"id": m.id, "display_name": m.id}
                    for m in client.models.list()
                    if m.id.startswith("gpt-") or m.id.startswith("o1") or m.id.startswith("o3")
                ],
                key=lambda m: m["id"],
                reverse=True,
            )
        except Exception:
            models = []
        cls._model_cache["models"] = models
        cls._model_cache["ts"] = now
        return models

    def __init__(
        self,
        api_key: str,
        initial_history: list[dict],
        model: str = DEFAULT_MODEL,
    ) -> None:
        self._client = _openai.OpenAI(api_key=api_key, max_retries=0)
        self._attach_cancellable_transport(getattr(self._client, "_client", None))
        self._model = model
        # OpenAI uses the same role/content format as our neutral history format.
        self._history: list[dict] = list(initial_history)

    @property
    def label(self) -> str:
        return f"openai:{self._model}"

    @property
    def supports_attachments(self) -> bool:
        return False

    @property
    def profile(self):
        return resolve_profile("openai", self._model)

    def _timeout(self):
        """Connect within first_event_s; a stream silent for stream_idle_s is a stall."""
        return _openai.Timeout(self.limits.stream_idle_s, connect=self.limits.first_event_s)

    def _thinking_kwargs(self, oneshot=False):
        from ..config import get_settings

        return openai_thinking(self.profile, "low" if oneshot else get_settings().thinking_effort)

    def stream_turn(self, system, user_input, on_token, attachments=None):
        if attachments:
            raise NotImplementedError("OpenAI backend does not support file attachments")

        self._history.append({"role": "user", "content": user_input})
        response_text = ""
        memories_saved: list[tuple[str, str]] = []
        plan_changes: list[dict] = []

        while True:
            plan = self._begin_round(system)
            messages = [{"role": "system", "content": system}, *self._history]

            full_content = ""
            # tool_calls_by_index accumulates streaming tool-call deltas
            tool_calls_by_index: dict[int, dict] = {}
            reported = Usage()
            finish = None

            with self._transport_stream(
                lambda: self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,
                    tools=self._tool_definitions(),
                    # The reply round keeps the tools in the request and forbids calling them.
                    tool_choice="none" if plan.kind == "reply" else "auto",
                    stream=True,
                    max_completion_tokens=plan.max_tokens,
                    stream_options={"include_usage": True},
                    timeout=self._timeout(),
                    **self._thinking_kwargs(),
                )
            ) as stream:
                for chunk in stream:
                    self._on_event()
                    if getattr(chunk, "usage", None) is not None:
                        reported = openai_usage(chunk.usage)
                    if chunk.choices and chunk.choices[0].finish_reason:
                        finish = chunk.choices[0].finish_reason
                    delta = chunk.choices[0].delta if chunk.choices else None
                    if delta is None:
                        continue

                    if delta.content:
                        on_token(delta.content)
                        full_content += delta.content

                    if delta.tool_calls:
                        for tc_delta in delta.tool_calls:
                            idx = tc_delta.index
                            if idx not in tool_calls_by_index:
                                tool_calls_by_index[idx] = {
                                    "id": "",
                                    "name": "",
                                    "arguments": "",
                                }
                            if tc_delta.id:
                                tool_calls_by_index[idx]["id"] = tc_delta.id
                            if tc_delta.function:
                                if tc_delta.function.name:
                                    self._budget.output(tc_delta.function.name)
                                    tool_calls_by_index[idx]["name"] += tc_delta.function.name
                                if tc_delta.function.arguments:
                                    self._budget.output(tc_delta.function.arguments)
                                    tool_calls_by_index[idx][
                                        "arguments"
                                    ] += tc_delta.function.arguments

            self._budget.usage(reported)
            tool_calls = [tool_calls_by_index[i] for i in sorted(tool_calls_by_index)]

            # Build the assistant history entry
            if tool_calls:
                self._history.append(
                    {
                        "role": "assistant",
                        "content": full_content or None,
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {
                                    "name": tc["name"],
                                    "arguments": tc["arguments"],
                                },
                            }
                            for tc in tool_calls
                        ],
                    }
                )
            else:
                self._history.append({"role": "assistant", "content": full_content})
                response_text += full_content

            if not self._end_round(plan, cut_off=finish == "length", calls=len(tool_calls)):
                break

            # Execute tool calls and append results. Arguments that do not parse are not run:
            # the model is told, rather than given {} to run.
            for tc in tool_calls:
                try:
                    args = json.loads(tc["arguments"])
                    if not isinstance(args, dict):
                        args = None
                except json.JSONDecodeError:
                    args = None
                result = self._run_call(tc["name"], args, memories_saved, plan_changes)
                self._history.append({"role": "tool", "tool_call_id": tc["id"], "content": result})

        return response_text, memories_saved, plan_changes

    def _stateless_turn(self, system, user_input, on_token):
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_input},
        ]
        response_text = ""
        usage = None
        with self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            stream=True,
            stream_options={"include_usage": True},
            max_completion_tokens=min(16000, self.profile.max_output),
            **self._thinking_kwargs(oneshot=True),
        ) as stream:
            for chunk in stream:
                if getattr(chunk, "usage", None) is not None:
                    usage = openai_usage(chunk.usage)
                delta = chunk.choices[0].delta if chunk.choices else None
                if delta and delta.content:
                    on_token(delta.content)
                    response_text += delta.content
        return response_text, usage
