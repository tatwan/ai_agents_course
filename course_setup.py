"""The settings every lab starts from. Lab 00 writes these lines by hand and explains each one."""
from pathlib import Path
import os
from dotenv import dotenv_values

# The repository folder is the first folder, from here upwards, that holds models.env
HERE = Path(__file__).resolve().parent
ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents, HERE] if (p / "models.env").exists())

# Models and prices come from models.env; a non-empty value in .env replaces one of them
settings = dotenv_values(ROOT / "models.env")
local = dotenv_values(ROOT / ".env")
settings.update({name: value for name, value in local.items() if name in settings and value})

# Keys come from the environment or .env, and are never printed. Only OPENAI_API_KEY is required
for name in ("OPENAI_API_KEY", "GEMINI_API_KEY", "PINECONE_API_KEY", "LANGSMITH_API_KEY"):
    if local.get(name):
        os.environ.setdefault(name, local[name])
assert os.environ.get("OPENAI_API_KEY"), "Put OPENAI_API_KEY in .env at the repository folder (copy .env.example)."
del local

MODEL = settings["MODEL_DEFAULT"]
EFFORT = settings["REASONING_EFFORT"] or None
