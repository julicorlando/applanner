"""Chamada aos provedores de IA (mesmo desenho do Axion Social: Ollama local gratuito, Gemini ou OpenAI compatível)."""
from dataclasses import dataclass

import requests
from django.conf import settings


@dataclass
class AIResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class AIProviderError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _post(url, payload, headers, timeout):
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise AIProviderError(f"Sem comunicação com o provedor ({exc.__class__.__name__}).") from exc
    if response.status_code >= 400:
        raise AIProviderError(f"O provedor recusou a chamada (HTTP {response.status_code}).", response.status_code)
    try:
        return response.json()
    except ValueError as exc:
        raise AIProviderError("Resposta inválida do provedor.") from exc


def generate(provider, system, prompt, max_tokens=600):
    timeout = getattr(settings, "AI_TIMEOUT", 240)
    kind = provider.kind
    if kind == "ollama":
        base = (provider.base_url or getattr(settings, "AI_OLLAMA_URL", "")).rstrip("/")
        if not base:
            raise AIProviderError("Informe a URL do Ollama.")
        data = _post(f"{base}/api/chat", {
            "model": provider.model, "stream": False, "keep_alive": "30m", "think": False,
            "options": {"num_predict": max_tokens, "num_ctx": 4096, "temperature": 0.4},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }, {}, timeout)
        return AIResult((data.get("message") or {}).get("content", ""), data.get("prompt_eval_count", 0) or 0,
                        data.get("eval_count", 0) or 0)
    if kind == "gemini":
        base = (provider.base_url or "https://generativelanguage.googleapis.com").rstrip("/")
        data = _post(f"{base}/v1beta/models/{provider.model}:generateContent", {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.4},
        }, {"x-goog-api-key": provider.api_key}, timeout)
        parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts", [])
        usage = data.get("usageMetadata", {})
        return AIResult("".join(part.get("text", "") for part in parts), usage.get("promptTokenCount", 0),
                        usage.get("candidatesTokenCount", 0))
    if kind == "openai":
        base = (provider.base_url or "https://api.openai.com").rstrip("/")
        data = _post(f"{base}/v1/chat/completions", {
            "model": provider.model, "max_tokens": max_tokens, "temperature": 0.4,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }, {"Authorization": f"Bearer {provider.api_key}"}, timeout)
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIProviderError("O provedor não retornou texto.") from exc
        usage = data.get("usage", {})
        return AIResult(text or "", usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
    raise AIProviderError("Provedor desconhecido.")


def ollama_models(provider):
    base = (provider.base_url or getattr(settings, "AI_OLLAMA_URL", "")).rstrip("/")
    try:
        data = requests.get(f"{base}/api/tags", timeout=10).json()
    except (requests.RequestException, ValueError) as exc:
        raise AIProviderError("Ollama fora do ar ou ainda iniciando.") from exc
    return [row.get("name", "") for row in data.get("models", [])]


def ollama_pull(provider):
    """Baixa o modelo no Ollama (primeira vez leva alguns minutos, ~2 GB para o qwen2.5:3b)."""
    base = (provider.base_url or getattr(settings, "AI_OLLAMA_URL", "")).rstrip("/")
    _post(f"{base}/api/pull", {"model": provider.model, "stream": False}, {}, 3500)
