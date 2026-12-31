"""Load pure modules by path so tests need no Home Assistant install."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "alexa_home_media"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


parser = load("ahm_parser", COMPONENT / "parser.py")
index = load("ahm_index", COMPONENT / "index.py")
tokens = load("ahm_tokens", COMPONENT / "tokens.py")
audio = load("ahm_audio", COMPONENT / "audio.py")
skill = load("ahm_skill", ROOT / "skill" / "lambda_function.py")
