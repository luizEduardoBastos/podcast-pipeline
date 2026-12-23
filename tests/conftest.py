"""Prepara os testes: troca o boto3 por versões falsas, para que as Lambdas
possam ser testadas no seu computador sem chamar a AWS nem gastar nada."""
import importlib.util
import os
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

RAIZ = Path(__file__).resolve().parent.parent


class ClientError(Exception):
    def __init__(self, error_response, operation_name="op"):
        super().__init__(error_response)
        self.response = error_response


def _instalar_boto3_falso():
    boto3 = types.ModuleType("boto3")
    boto3.client = MagicMock(side_effect=lambda *a, **k: MagicMock())
    boto3.resource = MagicMock(side_effect=lambda *a, **k: MagicMock())

    botocore = types.ModuleType("botocore")
    config = types.ModuleType("botocore.config")
    config.Config = MagicMock()
    exceptions = types.ModuleType("botocore.exceptions")
    exceptions.ClientError = ClientError

    sys.modules.update({
        "boto3": boto3,
        "botocore": botocore,
        "botocore.config": config,
        "botocore.exceptions": exceptions,
    })


_instalar_boto3_falso()

os.environ.update({
    "MODEL_ID": "modelo-de-teste",
    "WORK_BUCKET": "work",
    "AUDIO_BUCKET": "audio",
    "FEED_BUCKET": "feed",
    "TABELA": "episodes",
    "CDN_URL": "https://exemplo.cloudfront.net/",
    "NOME_A": "Ana",
    "NOME_B": "Bruno",
    "VOZ_A": "Camila",
    "VOZ_B": "Leo",
    "PODCAST_TITULO": "Notas & Podcast",
    "PODCAST_DESCRICAO": "Descrição <teste>",
    "PODCAST_AUTOR": "Autor",
    "PODCAST_EMAIL": "autor@exemplo.com",
    "PODCAST_CATEGORIA": "Technology",
    "PODCAST_SITE": "https://exemplo.cloudfront.net",
})


def carregar_lambda(pasta):
    """Importa lambdas/<pasta>/app.py com um nome próprio (todas se chamam app.py)."""
    caminho = RAIZ / "lambdas" / pasta / "app.py"
    spec = importlib.util.spec_from_file_location(f"lambda_{pasta}", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def validar():
    return carregar_lambda("validar_nota")


@pytest.fixture
def gerar():
    return carregar_lambda("gerar_roteiro")


@pytest.fixture
def sintetizar():
    return carregar_lambda("sintetizar_audio")


@pytest.fixture
def publicar():
    return carregar_lambda("publicar_episodio")
