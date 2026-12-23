"""Lambda b: transforma a nota num roteiro de dois apresentadores com o Bedrock."""
import json
import os

import boto3
from botocore.config import Config

s3 = boto3.client("s3")
bedrock = boto3.client(
    "bedrock-runtime",
    config=Config(read_timeout=290, retries={"max_attempts": 3, "mode": "adaptive"}),
)

MODEL_ID = os.environ["MODEL_ID"]
WORK_BUCKET = os.environ["WORK_BUCKET"]
NOME_A, NOME_B = os.environ["NOME_A"], os.environ["NOME_B"]
MAX_TOKENS = int(os.environ.get("MAX_TOKENS", "8000"))
MAX_FALA = 1500  # mantém cada fala bem abaixo do limite do Polly

SISTEMA = f"""Você é roteirista de um podcast em português do Brasil com dois
apresentadores: {NOME_A} (apresentador A), que conduz a conversa, e {NOME_B}
(apresentador B), que comenta, pergunta e traz exemplos.

Regras:
- Use apenas fatos que estão na nota. Não invente dados, nomes ou números.
- Tom natural de conversa, frases curtas, sem marcações de cena,
  sem emojis e sem markdown dentro das falas.
- Abra com uma saudação e o tema; feche com um resumo e uma despedida.
- Cada fala tem no máximo {MAX_FALA} caracteres.
- Responda SOMENTE com um objeto JSON no formato:
  {{"titulo": str, "descricao": str,
    "falas": [{{"apresentador": "A" ou "B", "texto": str}}]}}"""


class RoteiroInvalido(Exception):
    """O modelo devolveu algo fora do formato; vale uma nova tentativa."""


def _extrair_json(texto):
    inicio, fim = texto.find("{"), texto.rfind("}")
    if inicio == -1 or fim == -1:
        raise RoteiroInvalido("O modelo não devolveu JSON")
    try:
        return json.loads(texto[inicio:fim + 1])
    except json.JSONDecodeError as e:
        raise RoteiroInvalido(f"JSON inválido: {e}")


def _validar(roteiro):
    falas = roteiro.get("falas")
    if not isinstance(falas, list) or len(falas) < 2:
        raise RoteiroInvalido("Roteiro sem falas suficientes")
    for f in falas:
        if f.get("apresentador") not in ("A", "B") or not f.get("texto", "").strip():
            raise RoteiroInvalido(f"Fala malformada: {f}")
        if len(f["texto"]) > MAX_FALA * 2:
            raise RoteiroInvalido("Fala longa demais")


def handler(event, context):
    nota = s3.get_object(Bucket=event["bucket"], Key=event["key"])["Body"].read().decode("utf-8")

    resposta = bedrock.converse(
        modelId=MODEL_ID,
        system=[{"text": SISTEMA}],
        messages=[{"role": "user", "content": [{"text": f"Nota do episódio:\n\n{nota}"}]}],
        inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": 0.7},
    )
    texto = resposta["output"]["message"]["content"][0]["text"]

    roteiro = _extrair_json(texto)
    _validar(roteiro)

    roteiro_key = f"roteiros/{event['episodeId']}.json"
    s3.put_object(
        Bucket=WORK_BUCKET,
        Key=roteiro_key,
        Body=json.dumps(roteiro, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json",
    )

    return {
        **event,
        "titulo": roteiro.get("titulo") or event["titulo"],
        "descricao": roteiro.get("descricao", ""),
        "roteiroKey": roteiro_key,
        "totalFalas": len(roteiro["falas"]),
    }
