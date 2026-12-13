import json
import os
from functools import lru_cache
import urllib.error
import urllib.request

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from config.settings import provider_key

load_dotenv()

DEFAULT_OLLAMA_MODELS = (
    "qwen2.5",
    "qwen2.5:1.5b",
    "qwen2.5:0.5b",
    "gemma4:e4b",
    "gemma3:1b",
    "qwen2.5:7b",
    "gemma3:4b",
    "gemma:4b",
    "phi4-mini:latest",
)


def _ollama_base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")


def _configured_ollama_models() -> list[str]:
    raw_models = os.getenv("OLLAMA_MODELS") or os.getenv("OLLAMA_MODEL")
    if not raw_models:
        return list(DEFAULT_OLLAMA_MODELS)
    return [model.strip() for model in raw_models.split(",") if model.strip()]


def _installed_ollama_models() -> set[str]:
    url = f"{_ollama_base_url()}/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return set()

    return {model.get("name", "") for model in payload.get("models", [])}


def _ollama_disabled() -> bool:
    return os.getenv("DISABLE_OLLAMA", "false").strip().lower() in {"1", "true", "yes"}


def _select_ollama_model() -> str | None:
    if _ollama_disabled():
        return None
    installed_models = _installed_ollama_models()
    if not installed_models:
        return None

    for model in _configured_ollama_models():
        if model in installed_models:
            return model
        matching_variants = sorted(
            installed_model
            for installed_model in installed_models
            if installed_model.startswith(f"{model}:")
        )
        if matching_variants:
            return matching_variants[0]

    completion_models = sorted(
        model
        for model in installed_models
        if not model.startswith("nomic-embed") and "embed" not in model
    )
    return completion_models[0] if completion_models else None


@lru_cache(maxsize=4)
def _ollama_client(model: str, base_url: str, temperature: float):
    from langchain_ollama import ChatOllama
    return ChatOllama(model=model, base_url=base_url, temperature=temperature)


def get_llm(temperature: float = 0.2, schema: dict | None = None):
    openai_api_key = provider_key("OPENAI_API_KEY")
    if openai_api_key:
        model_name = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        model = ChatOpenAI(
            model=model_name,
            api_key=openai_api_key,
            temperature=temperature,
        )
        if schema:
            return model.bind(response_format={"type": "json_schema", "json_schema": {
                "name": "transcript_response", "strict": True, "schema": schema,
            }})
        return model

    ollama_model = _select_ollama_model()
    if ollama_model:
        try:
            model = _ollama_client(ollama_model, _ollama_base_url(), temperature)
            return model.bind(format=schema) if schema else model
        except ImportError:
            print("Notice: langchain-ollama is not installed; skipping Ollama fallback.")

    mistral_api_key = provider_key("MISTRAL_API_KEY")
    if mistral_api_key:
        try:
            from langchain_mistralai import ChatMistralAI
        except ImportError:
            print("Notice: langchain-mistralai is not installed; skipping Mistral fallback.")
        else:
            model = ChatMistralAI(
                model=os.getenv("MISTRAL_MODEL", "mistral-small-latest"),
                api_key=mistral_api_key,
                temperature=temperature,
            )
            return model.bind(response_format={"type": "json_object"}) if schema else model

    raise RuntimeError("Configure an OpenAI or Mistral API key, or start a local Ollama model.")
