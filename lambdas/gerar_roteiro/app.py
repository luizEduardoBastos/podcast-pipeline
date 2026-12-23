"""Lambda b: transforma a nota num roteiro de dois apresentadores com o Bedrock."""
import json
import os
import urllib.error
import urllib.request

import boto3

s3 = boto3.client("s3")
ssm = boto3.client("ssm")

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


class AnthropicRecusou(Exception):
    pass


class AnthropicIndisponivel(Exception):
    pass


_chave = None


def _chave_api():
    global _chave
    if _chave is None:
        r = ssm.get_parameter(Name=os.environ["ANTHROPIC_PARAM"], WithDecryption=True)
        _chave = r["Parameter"]["Value"].strip()
    return _chave


def chamar_claude(sistema, texto_usuario, max_tokens):
    global _chave
    corpo = json.dumps({
        "model": MODEL_ID,
        "max_tokens": max_tokens,
        "system": sistema,
        "messages": [{"role": "user", "content": texto_usuario}],
    }).encode("utf-8")
    pedido = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=corpo, method="POST",
        headers={"x-api-key": _chave_api(),
                 "anthropic-version": "2023-06-01",
                 "content-type": "application/json"})
    try:
        with urllib.request.urlopen(pedido, timeout=270) as resp:
            dados = json.load(resp)
    except urllib.error.HTTPError as e:
        detalhe = e.read().decode("utf-8", "replace")[:500]
        if e.code == 401:
            _chave = None
        if e.code == 429 or e.code >= 500:
            raise AnthropicIndisponivel(f"HTTP {e.code}: {detalhe}")
        raise AnthropicRecusou(f"HTTP {e.code}: {detalhe}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise AnthropicIndisponivel(f"Falha de rede: {e}")
    if dados.get("stop_reason") == "max_tokens":
        raise RoteiroInvalido("Resposta cortada: aumente max_tokens")
    return "".join(b.get("text", "") for b in dados["content"] if b.get("type") == "text")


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

    texto = chamar_claude(SISTEMA, f"Nota do episódio:\n\n{nota}", MAX_TOKENS)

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
