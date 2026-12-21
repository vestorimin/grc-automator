"""Minimal OpenAI-compatible client for the local Basalt inference server.

Basalt exposes an OpenAI-compatible API, so the official `openai` package works
against it by pointing base_url at the local server. No API key is required;
a placeholder is supplied because the client insists on one.
"""

from openai import OpenAI

from ..utils.config import load_settings


class BasaltClient:
    """Thin wrapper around the chat-completions endpoint of a local server."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 18081,
        model: str = "qwen4-35b",
        max_tokens: int = 2048,
        temperature: float = 0.3,
    ):
        self.host = host
        self.port = port
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._client = OpenAI(
            base_url=f"http://{host}:{port}/v1",
            api_key="not-required",  # local server does not enforce keys
        )

    @classmethod
    def from_settings(cls) -> "BasaltClient":
        cfg = load_settings()["basalt_api"]
        return cls(
            host=cfg["host"],
            port=int(cfg["port"]),
            model=cfg["model"],
            max_tokens=int(cfg.get("max_tokens", 2048)),
            temperature=float(cfg.get("temperature", 0.3)),
        )

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}/v1"

    def is_available(self) -> bool:
        """True if the server answers a models list request."""
        try:
            self._client.models.list()
            return True
        except Exception:
            return False

    def chat(self, messages: list[dict]) -> str:
        """Send a chat completion request and return the assistant text."""
        response = self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
        )
        content = response.choices[0].message.content
        return (content or "").strip()