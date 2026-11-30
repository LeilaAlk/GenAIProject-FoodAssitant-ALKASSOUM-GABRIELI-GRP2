"""Configuration centrale (variables d'environnement, .env facultatif)."""
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except Exception:  # python-dotenv absent : on continue
    pass

DATA_DIR = ROOT / "data"
CORPUS_DIR = DATA_DIR / "corpus" if (DATA_DIR / "corpus" / "recipes.jsonl").exists() else DATA_DIR / "seed"
CACHE_DIR = ROOT / ".cache"
RESULTS_DIR = ROOT / "results"
TRACES_DIR = ROOT / "traces"
OUTPUTS_DIR = ROOT / "outputs"
TESTS_FILE = ROOT / "tests.jsonl"

LEVEL_NAMES = {0: "LLM seul", 1: "RAG", 2: "Agent outillé", 3: "Extension : RAG hybride"}
# Niveau 3 = niveau 2 avec recherche hybride BM25 + dense (RRF) : l'extension mesurée contre le niveau 2.
LEVEL_RETRIEVAL = {1: "dense", 2: "dense", 3: "hybrid"}


def _f(name, default):
    return float(os.getenv(name, default))


@dataclass
class Settings:
    provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "openai_compat"))
    base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"))
    model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "gpt-6-luna"))
    api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", ""))
    temperature: float = field(default_factory=lambda: _f("LLM_TEMPERATURE", 0.2))
    embed_backend: str = field(default_factory=lambda: os.getenv("EMBED_BACKEND", "auto"))
    embed_model: str = field(default_factory=lambda: os.getenv("EMBED_MODEL", "paraphrase-multilingual-MiniLM-L12-v2"))
    agent_max_steps: int = field(default_factory=lambda: int(os.getenv("AGENT_MAX_STEPS", "8")))
    agent_max_tokens: int = field(default_factory=lambda: int(os.getenv("AGENT_MAX_TOKENS", "40000")))
    # Modèles à raisonnement (gpt-6-luna : none|low|medium|high|xhigh|max, défaut API = medium). Vide = ne pas envoyer.
    reasoning_effort: str = field(default_factory=lambda: os.getenv("LLM_REASONING_EFFORT", "low"))
    # Budget de sortie minimal par appel : les tokens de raisonnement sont comptés dedans.
    min_output_tokens: int = field(default_factory=lambda: int(os.getenv("LLM_MIN_OUTPUT_TOKENS", "4000")))
    price_in_per_m: float = field(default_factory=lambda: _f("LLM_PRICE_IN_PER_M", 0))
    price_out_per_m: float = field(default_factory=lambda: _f("LLM_PRICE_OUT_PER_M", 0))
    chunking: str = field(default_factory=lambda: os.getenv("CHUNKING", "section"))
    top_k: int = 5
    # Seuils d'abstention (à calibrer : `python eval.py --calibrate`)
    dense_min: float | None = field(default_factory=lambda: float(os.environ["DENSE_MIN"]) if "DENSE_MIN" in os.environ else None)
    cache_llm: bool = field(default_factory=lambda: os.getenv("LLM_CACHE", "1") == "1")
