"""Proxy configuration for H-Claude model hierarchy.

Provides configuration for six proxy services:
- HC-Image (port 2407): Image generation (Gemini 3 Pro)
- HC-Opus (port 2410): Heavy reasoning (Claude Opus CLI spawn)
- HC-Pro (port 2411): Reasoning, QA (Gemini Pro CLI spawn)
- HC-Flash (port 2412): Fast execution, workers (Gemini Flash CLI spawn)
- HC-Flash-light (port 2413): Lightweight tasks (Gemini Flash Lite CLI spawn)
- HC-Open (port 2414): Coding tasks (OpenRouter + local tools)

Environment variable overrides:
- HC_IMAGE_PORT: Override image proxy port
- HC_OPUS_PORT: Override opus proxy port
- HC_PRO_PORT: Override pro proxy port
- HC_FLASH_PORT: Override flash proxy port
- HC_FLASH_LIGHT_PORT: Override flash-light proxy port
- HC_OPEN_PORT: Override open proxy port

SSoT: HC-Proxies/README.md
"""

import os
from dataclasses import dataclass


class ConfigError(Exception):
    """Raised when proxy configuration is invalid."""

    pass


@dataclass
class ModelConfig:
    """Configuration for a model proxy.

    Attributes:
        port: The port number the proxy listens on.
        base_url: Full base URL for API requests.
        name: Model identifier (flash, pro, opus).
    """

    port: int
    base_url: str
    name: str


# Default port assignments (HC-Proxies)
# SSoT: HC-Proxies/README.md
DEFAULT_PORTS = {
    "image": 2407,        # HC-Image (Image generation)
    "opus": 2410,         # HC-Opus (Claude Opus CLI spawn)
    "pro": 2411,          # HC-Pro (Gemini Pro CLI spawn)
    "flash": 2412,        # HC-Flash (Gemini Flash CLI spawn)
    "flash_light": 2413,  # HC-Flash-light (Gemini Flash Lite CLI spawn)
    "open": 2414,         # HC-Open (OpenRouter + local tools)
}

# Environment variable names for port overrides
ENV_VARS = {
    "image": "HC_IMAGE_PORT",
    "opus": "HC_OPUS_PORT",
    "pro": "HC_PRO_PORT",
    "flash": "HC_FLASH_PORT",
    "flash_light": "HC_FLASH_LIGHT_PORT",
    "open": "HC_OPEN_PORT",
}

# Static PROXIES dict with default configuration
PROXIES: dict[str, ModelConfig] = {
    name: ModelConfig(
        port=port,
        base_url=f"http://localhost:{port}",
        name=name,
    )
    for name, port in DEFAULT_PORTS.items()
}


def get_proxy_config(model_name: str) -> ModelConfig:
    """Get proxy configuration for a model, respecting env overrides.

    Args:
        model_name: One of 'image', 'opus', 'pro', 'flash', 'flash_light', 'open'.

    Returns:
        ModelConfig with port, base_url, and name.

    Raises:
        ConfigError: If model_name is invalid or env port is malformed.
    """
    if model_name not in DEFAULT_PORTS:
        valid_names = ", ".join(DEFAULT_PORTS.keys())
        raise ConfigError(f"Unknown model: '{model_name}'. Valid: {valid_names}")

    # Check for environment variable override
    env_var = ENV_VARS[model_name]
    env_port = os.environ.get(env_var)

    if env_port is not None:
        try:
            port = int(env_port)
        except ValueError:
            raise ConfigError(
                f"Invalid port in {env_var}: '{env_port}'. Must be an integer."
            )
        # Validate port range
        if not (1 <= port <= 65535):
            raise ConfigError(
                f"Invalid port in {env_var}: {port}. Must be in range 1-65535."
            )
    else:
        port = DEFAULT_PORTS[model_name]

    return ModelConfig(
        port=port,
        base_url=f"http://localhost:{port}",
        name=model_name,
    )
