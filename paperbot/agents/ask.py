"""One JSON answer from an AI, for the AI desk's graphs. The same providers and settings as the AI read on positions
(config scan.ai_monitor_provider / _model / _fallback_models / _effort): Groq's free tier by default, or Claude. Its
own system prompt and schema per call; the AI read itself (paperbot/coach.py) is left as it is."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..coach import NO_CREDIT, PROVIDER_LABELS, CoachError, cost, failed_generation, parse_json
from ..config import load_dotenv


@dataclass
class Answer:
    data: dict
    model: str
    provider: str
    tokens: int
    usd: float


Ask = Callable[[str, dict, str], Answer]  # (system prompt, JSON schema, the user's text) -> the answer


def _value(path: Path, name: str) -> str:
    try:
        for line in Path(path).read_text().splitlines():
            k, _, v = line.strip().partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def make_ask(cfg, root: Path) -> Ask:
    """An Ask for the configured provider, trying the fallback models in turn when one's free allowance is used up."""
    from ..llm import OPENAI_COMPATIBLE

    sc = cfg.scan
    provider = sc.ai_monitor_provider
    env_name = "ANTHROPIC_API_KEY" if provider == "anthropic" else OPENAI_COMPATIBLE[provider].key_env
    load_dotenv(Path(root) / ".env")
    key = _value(Path(root) / ".env", env_name) or os.environ.get(env_name, "")
    label = PROVIDER_LABELS.get(provider, provider)
    if not key:
        def missing(system: str, schema: dict, text: str) -> Answer:
            raise CoachError(f"Add your {label} API key to .env ({env_name}=...) to use the AI plan.", 600)
        return missing
    if provider == "anthropic":
        import anthropic

        client: Any = anthropic.Anthropic(api_key=key, timeout=120.0, max_retries=2)
        models = [sc.ai_monitor_model]
    else:
        import openai

        info = OPENAI_COMPATIBLE[provider]
        client = openai.OpenAI(base_url=info.base_url, api_key=key, timeout=120.0, max_retries=1)
        models = list(dict.fromkeys([sc.ai_monitor_model, *sc.ai_monitor_fallback_models]))

    def ask(system: str, schema: dict, text: str) -> Answer:
        last: CoachError | None = None
        for model in models:
            try:
                if provider == "anthropic":
                    return _claude(client, model, sc.ai_monitor_effort, system, schema, text)
                return _openai(client, provider, model, sc.ai_monitor_effort, system, schema, text)
            except CoachError as e:
                last = e
                if not e.spent:  # only a used-up daily allowance moves on to the next model
                    raise
        raise last or CoachError(f"No {label} model left to ask today.", 1800)

    return ask


def _claude(client: Any, model: str, effort: str, system: str, schema: dict, text: str) -> Answer:
    import anthropic

    try:
        resp = client.beta.messages.create(
            model=model, max_tokens=8000, system=system, messages=[{"role": "user", "content": text}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}})
    except anthropic.AuthenticationError:
        raise CoachError("Anthropic refused the API key (ANTHROPIC_API_KEY in .env).", 600) from None
    except anthropic.BadRequestError as e:
        if "credit balance" in str(e.message).lower():
            raise CoachError(NO_CREDIT, 300) from None
        raise CoachError(f"Claude API error 400: {e.message}", 300) from None
    except anthropic.RateLimitError as e:
        raise CoachError(f"Claude rate limited: {e.message}", 120) from None
    except anthropic.APIStatusError as e:
        raise CoachError(f"Claude API error {e.status_code}: {e.message}", 120) from None
    except anthropic.APIConnectionError:
        raise CoachError("Claude unreachable (network)", 60) from None
    used = {k: int(getattr(resp.usage, k, 0) or 0) for k in
            ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
    if resp.stop_reason != "end_turn":
        raise CoachError(f"Claude stopped early ({resp.stop_reason})")
    raw = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
    return Answer(parse_json(raw, "Claude"), str(getattr(resp, "model", model)), "anthropic", sum(used.values()), cost(model, used))


def _openai(client: Any, provider: str, model: str, effort: str, system: str, schema: dict, text: str) -> Answer:
    import openai

    label = PROVIDER_LABELS.get(provider, provider)
    kwargs: dict[str, Any] = dict(
        model=model, messages=[{"role": "system", "content": system}, {"role": "user", "content": text}],
        max_completion_tokens=4000,
        response_format={"type": "json_schema", "json_schema": {"name": "desk_answer", "schema": schema,
                                                                 "strict": "gpt-oss" in model}})
    if "gpt-oss" in model:
        kwargs["reasoning_effort"] = effort if effort in ("low", "medium", "high") else "medium"
    if model.startswith("qwen"):
        kwargs["extra_body"] = {"reasoning_format": "hidden"}
    who = f"{label} {model}"
    try:
        try:
            resp = client.chat.completions.create(**kwargs)
        except openai.BadRequestError as e:
            gen = failed_generation(e)  # Groq's strict schema check turned the answer down: check it here instead
            if gen is None:
                raise
            try:
                return Answer(parse_json(gen, label), model, provider, (len(system) + len(text) + len(gen)) // 4, 0.0)
            except CoachError:
                kwargs["response_format"]["json_schema"]["strict"] = False
                resp = client.chat.completions.create(**kwargs)
    except openai.AuthenticationError:
        raise CoachError(f"{label} refused the API key: check it in .env.", 600) from None
    except openai.RateLimitError as e:
        t = str(e.message).lower()
        if "per day" in t or "(tpd)" in t or "(rpd)" in t or "daily" in t:
            raise CoachError(f"{who}: today's free allowance is used up.", 0, spent=model) from None
        if "credit" in t or "quota" in t or "billing" in t:  # OpenAI's "You have no credits remaining" is a 429 too
            raise CoachError(f"{who}: no API credit left on the account (add credit in its billing settings).", 0,
                             spent=model) from None
        raise CoachError(f"{who} is busy (rate limit); try again in a minute.", 60) from None
    except openai.APIStatusError as e:
        raise CoachError(f"{who} API error {e.status_code}: {e.message}", 120) from None
    except openai.APIConnectionError:
        raise CoachError(f"{label} unreachable (network)", 60) from None
    choice = resp.choices[0]
    if choice.finish_reason == "length":
        raise CoachError(f"{who} ran out of room before finishing its answer", 60)
    usage = resp.usage
    tokens = int(getattr(usage, "prompt_tokens", 0) or 0) + int(getattr(usage, "completion_tokens", 0) or 0)
    return Answer(parse_json(choice.message.content or "", label), str(getattr(resp, "model", model)), provider, tokens, 0.0)
