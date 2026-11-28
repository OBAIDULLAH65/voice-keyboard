"""Public surface of the engine package.

``Engine`` (faster-whisper) and ``QwenEngine`` (transformers) share the
``transcribe_file`` / ``transcribe_bytes`` API; ``build_engine`` picks
one per language from the app config (see factory.py).
"""

from .engine import Engine
from .factory import build_engine
from .qwen_engine import QwenEngine

__all__ = ["Engine", "QwenEngine", "build_engine"]
