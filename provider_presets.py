"""Named provider/model presets for quick local matchups."""

PROVIDER_PRESETS = {
    "openai": {
        "provider": "openai",
        "model": "gpt-5.5",
    },
    "anthropic": {
        "provider": "anthropic",
        "model": "claude-sonnet-4-6",
    },
    "gemini": {
        "provider": "gemini",
        "model": "gemini-3.1-flash-lite",
    },
    "cohere": {
        "provider": "cohere",
        "model": "command-a-03-2025",
    },
    "deepseek": {
        "provider": "deepseek",
        "model": "deepseek-v4-flash",
    },
    "grok": {
        "provider": "grok",
        "model": "grok-4.3",
    },
    "mistral": {
        "provider": "mistral",
        "model": "mistral-large-latest",
    },
}


def apply_preset(agent_id: str, preset_name: str):
    """Set provider/model env vars for one agent from a preset."""
    import os

    preset = PROVIDER_PRESETS[preset_name]
    os.environ[f"SDE_PROVIDER_{agent_id}"] = preset["provider"]
    os.environ[f"SDE_MODEL_{agent_id}"] = preset["model"]
