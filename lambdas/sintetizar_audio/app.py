"""Lambda c: gera o áudio de cada fala com o Polly e junta tudo num MP3."""
import io
import json
import os
import re

import boto3
from botocore.config import Config

s3 = boto3.client("s3")
polly = boto3.client("polly", config=Config(retries={"max_attempts": 8, "mode": "adaptive"}))

WORK_BUCKET = os.environ["WORK_BUCKET"]
AUDIO_BUCKET = os.environ["AUDIO_BUCKET"]
VOZES = {"A": os.environ["VOZ_A"], "B": os.environ["VOZ_B"]}
ENGINE = os.environ.get("ENGINE", "generative")
IDIOMA = os.environ.get("IDIOMA", "pt-BR")
LIMITE = 2500  # folga abaixo dos 3.000 caracteres por chamada


def _trechos(texto):
    """Quebra textos longos em frases, sem passar do LIMITE."""
    if len(texto) <= LIMITE:
        return [texto]
    partes, atual = [], ""
    for frase in re.split(r"(?<=[.!?])\s+", texto):
        # Uma "frase" sem pontuação maior que o limite é cortada à força
        while len(frase) > LIMITE:
            if atual:
                partes.append(atual)
                atual = ""
            partes.append(frase[:LIMITE])
            frase = frase[LIMITE:]
        if atual and len(atual) + len(frase) + 1 > LIMITE:
            partes.append(atual)
            atual = frase
        else:
            atual = f"{atual} {frase}".strip()
    if atual:
        partes.append(atual)
    return partes


def _sintetizar(texto, voz):
    r = polly.synthesize_speech(
        Text=texto, VoiceId=voz, Engine=ENGINE, LanguageCode=IDIOMA,
        OutputFormat="mp3", SampleRate="24000",  # mesma taxa nas duas vozes
    )
    return r["AudioStream"].read()


def handler(event, context):
    obj = s3.get_object(Bucket=WORK_BUCKET, Key=event["roteiroKey"])
    roteiro = json.loads(obj["Body"].read())

    mp3 = io.BytesIO()
    for fala in roteiro["falas"]:
        voz = VOZES[fala["apresentador"]]
        for trecho in _trechos(fala["texto"].strip()):
            mp3.write(_sintetizar(trecho, voz))

    audio_key = f"episodios/{event['episodeId']}.mp3"
    dados = mp3.getvalue()
    s3.put_object(
        Bucket=AUDIO_BUCKET, Key=audio_key, Body=dados,
        ContentType="audio/mpeg",
        CacheControl="public, max-age=31536000, immutable",
    )
    return {**event, "audioKey": audio_key, "tamanhoBytes": len(dados)}
