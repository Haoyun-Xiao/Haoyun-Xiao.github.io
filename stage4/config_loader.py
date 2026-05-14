from __future__ import annotations

from pathlib import Path

import yaml


STAGE4_DIR = Path(__file__).resolve().parent


def load_stage4_config() -> dict:
    with open(STAGE4_DIR / 'config.yaml', 'r', encoding='utf-8') as file:
        return yaml.safe_load(file)

