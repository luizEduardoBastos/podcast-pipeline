"""Lambda a: valida a nota enviada ao bucket de entrada e cria o episodeId."""
import os
import re
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError

s3 = boto3.client("s3")

EXTENSOES = (".txt", ".md")
MAX_BYTES = 1_000_000
MIN_CARACTERES = int(os.environ.get("MIN_CARACTERES", "200"))
MAX_CARACTERES = int(os.environ.get("MAX_CARACTERES", "40000"))


class NotaInvalida(Exception):
    """Erro de negócio: não adianta tentar de novo."""


def _head(bucket, key):
    # A chave pode chegar codificada (espaços viram '+')
    try:
        return key, s3.head_object(Bucket=bucket, Key=key)
    except ClientError as e:
        if e.response["Error"]["Code"] != "404":
            raise
        decodificada = unquote_plus(key)
        return decodificada, s3.head_object(Bucket=bucket, Key=decodificada)


def _titulo(texto, nome_arquivo):
    for linha in texto.splitlines():
        if linha.startswith("# "):
            return linha[2:].strip()
    return nome_arquivo.replace("-", " ").replace("_", " ").strip().capitalize()


def _slug(nome):
    return re.sub(r"[^a-z0-9]+", "-", nome.lower()).strip("-") or "episodio"


def handler(event, context):
    bucket, key = event["bucket"], event["key"]

    if not key.lower().endswith(EXTENSOES):
        raise NotaInvalida(f"Extensão não suportada: {key}")

    key, meta = _head(bucket, key)
    if meta["ContentLength"] > MAX_BYTES:
        raise NotaInvalida("Arquivo maior que 1 MB")

    corpo = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    try:
        texto = corpo.decode("utf-8").strip()
    except UnicodeDecodeError:
        raise NotaInvalida("A nota precisa estar em UTF-8")

    if not MIN_CARACTERES <= len(texto) <= MAX_CARACTERES:
        raise NotaInvalida(
            f"A nota tem {len(texto)} caracteres; o aceito é "
            f"de {MIN_CARACTERES} a {MAX_CARACTERES}")

    nome = os.path.splitext(os.path.basename(key))[0]
    etag = meta["ETag"].strip('"')

    return {
        "bucket": bucket,
        "key": key,
        "episodeId": f"{_slug(nome)}-{etag[:8]}",  # mesma nota = mesmo ID
        "titulo": _titulo(texto, nome),
        "caracteres": len(texto),
    }
