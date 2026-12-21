"""Lia's settings: variables ``LIA_*`` and Docker secrets (``/run/secrets/lia_*``)."""

from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from lia.loop import CONVERSATION_BUDGET_SECONDS, MIN_CALL_SECONDS
from lia.store import HISTORY_MESSAGES, RETENTION_DAYS

DOCKER_SECRETS_DIR = Path("/run/secrets")
Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LIA_",
        extra="ignore",
        hide_input_in_errors=True,
        secrets_dir=DOCKER_SECRETS_DIR if DOCKER_SECRETS_DIR.is_dir() else None,
    )

    ha_token: SecretStr
    """Token of Home Assistant (secret ``lia_ha_token``): the conversation and the model."""
    servers: dict[str, AnyHttpUrl]
    """The MCP servers Lia uses, by name, in order (``LIA_SERVERS``, JSON:
    ``{"name": "http://.../mcp"}``); the first that serves the turn's tools leads the turn."""
    server_tokens: dict[str, SecretStr] = {}
    """Lia's token at each server: the secret ``lia_<name>_token`` (read when not given)."""
    call_timeout_seconds: float = 120.0
    """One call to a server (a call may compute for a while, such as a re-plan)."""
    review_tools: Annotated[frozenset[str], NoDecode] = frozenset()
    """Tools of the other servers that a review turn may use (``LIA_REVIEW_TOOLS``, names
    separated by commas). A fixed list, since a server's ``readOnlyHint`` is not trusted: only
    reads that import nothing (never coachbox's ``check_mail``)."""
    data_dir: Path = Path("/data")
    """Lia's SQLite database (history of the conversations, model chosen): a volume."""
    history_messages: int = Field(default=HISTORY_MESSAGES, ge=0)
    retention_days: int = Field(default=RETENTION_DAYS, ge=1)
    conversation_budget_seconds: float = Field(
        default=CONVERSATION_BUDGET_SECONDS, gt=MIN_CALL_SECONDS
    )
    """Below ``MIN_CALL_SECONDS``, no model call would ever start."""

    assistant_name: str = Field(default="Lia", min_length=1, max_length=60)
    system_prompt: str | None = None
    """Who the assistant is and how it speaks; replaces the default one, built on the name."""
    system_prompt_file: Path | None = None
    """``system_prompt`` from a file (a long text, a Docker config)."""

    llm_model: str = Field(default="claude-opus-5-5", pattern=r"^claude-[a-z0-9.-]{2,60}$")
    """Claude model used until one is chosen in Home Assistant."""
    llm_effort: Effort = "medium"
    """Default: enough reasoning to notice a missing or ambiguous value before acting."""
    llm_max_tokens: int = Field(default=16_000, gt=0)
    """Room for the reasoning and the answer of one model call (both count)."""
    anthropic_api_key: SecretStr | None = None
    """Key of the Claude API (secret ``lia_anthropic_api_key``). Without it, Lia says so."""

    @field_validator("review_tools", mode="before")
    @classmethod
    def _names(cls, value: Any) -> Any:
        if isinstance(value, str):
            return frozenset(name.strip() for name in value.split(",") if name.strip())
        return value

    @model_validator(mode="after")
    def _prompt_from_its_file(self) -> Self:
        if self.system_prompt_file is not None:
            if self.system_prompt:
                raise ValueError("LIA_SYSTEM_PROMPT and LIA_SYSTEM_PROMPT_FILE: only one")
            self.system_prompt = self.system_prompt_file.read_text(encoding="utf-8").strip()
        if self.system_prompt is not None and not self.system_prompt.strip():
            self.system_prompt = None  # an empty variable keeps the default
        return self

    @model_validator(mode="after")
    def _servers_with_their_token(self) -> Self:
        if not self.servers:
            raise ValueError("LIA_SERVERS: at least one MCP server")
        for name in self.servers:
            if not name.isidentifier() or not name.islower():
                raise ValueError(f"LIA_SERVERS: invalid server name {name!r}")
            if name == "ha":  # lia_ha_token is Home Assistant's token to Lia, never sent away
                raise ValueError("LIA_SERVERS: no server named 'ha' (lia_ha_token is HA's token)")
            secret = DOCKER_SECRETS_DIR / f"lia_{name}_token"
            if name not in self.server_tokens and secret.is_file():
                self.server_tokens[name] = SecretStr(secret.read_text(encoding="utf-8").strip())
            if name not in self.server_tokens:
                raise ValueError(f"missing token of server {name!r} (secret lia_{name}_token)")
        return self
