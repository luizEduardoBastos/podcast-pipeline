"""Lê as configurações do projeto.

- config.json: configurações públicas (vão para o GitHub).
- config.local.json: dados pessoais, como o e-mail (NÃO vão para o GitHub;
  o .gitignore impede). Copie config.local.example.json para criar o seu.
- Variável de ambiente PODCAST_EMAIL: substitui o e-mail (usada no GitHub Actions).
"""
import json
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EMAIL_EXEMPLO = "seu-email@exemplo.com"


def carregar_config():
    cfg = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))

    local = RAIZ / "config.local.json"
    if local.exists():
        cfg.update(json.loads(local.read_text(encoding="utf-8")))

    if os.environ.get("PODCAST_EMAIL"):
        cfg["email"] = os.environ["PODCAST_EMAIL"]

    email = cfg.get("email", "")
    if "@" not in email or email == EMAIL_EXEMPLO:
        raise SystemExit(
            "\nFalta o seu e-mail.\n"
            "1. Copie config.local.example.json para config.local.json\n"
            "2. Troque o e-mail de exemplo pelo seu\n"
            "(ou defina a variável de ambiente PODCAST_EMAIL)\n")
    return cfg
