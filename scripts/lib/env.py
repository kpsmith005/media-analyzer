"""Environment and API key management for media-analyzer skill."""

import os
from pathlib import Path
from typing import Dict, Optional

CONFIG_DIR = Path.home() / ".config" / "media-analyzer"
CONFIG_FILE = CONFIG_DIR / ".env"


def load_env_file(path: Path) -> Dict[str, str]:
    """Load environment variables from a file."""
    env = {}
    if not path.exists():
        return env

    with open(path, 'r') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' in line:
                key, _, value = line.partition('=')
                key = key.strip()
                value = value.strip()
                if value and value[0] in ('"', "'") and value[-1] == value[0]:
                    value = value[1:-1]
                if key and value:
                    env[key] = value
    return env


def get_key(name: str) -> Optional[str]:
    """Get an API key from environment or config file."""
    value = os.environ.get(name)
    if value:
        return value
    file_env = load_env_file(CONFIG_FILE)
    return file_env.get(name)


def require_key(name: str) -> str:
    """Get an API key or raise with setup instructions."""
    value = get_key(name)
    if not value:
        raise RuntimeError(
            f"Missing {name}. Add it to {CONFIG_FILE}\n"
            f"Example:\n  {name}=your_key_here"
        )
    return value


def config_exists() -> bool:
    """Check if configuration file exists."""
    return CONFIG_FILE.exists()
