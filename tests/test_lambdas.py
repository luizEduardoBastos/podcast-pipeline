"""Testes das regras de cada Lambda (rodam em segundos, sem AWS)."""
import io
import json
import xml.etree.ElementTree as ET

import pytest


# ---------------------------------------------------------------- a. validar
def _s3_com_nota(texto, etag='"abcdef1234567890"'):
    corpo = texto.encode("utf-8")
    s3 = __import__("unittest.mock").mock.MagicMock()
    s3.head_object.return_value = {"ContentLength": len(corpo), "ETag": etag}
    s3.get_object.return_value = {"Body": io.BytesIO(corpo)}
    return s3


def test_titulo_vem_do_primeiro_cabecalho(validar):
    assert validar._titulo("intro\n# Meu Tema\ntexto", "arquivo") == "Meu Tema"


def test_titulo_usa_nome_do_arquivo_sem_cabecalho(validar):
    assert validar._titulo("só texto", "minha-nota_nova") == "Minha nota nova"


def test_extensao_invalida_nem_chama_o_s3(validar):
    validar.s3 = _s3_com_nota("x")
    with pytest.raises(validar.NotaInvalida):
        validar.handler({"bucket": "b", "key": "foto.png"}, None)
    validar.s3.head_object.assert_not_called()


def test_nota_curta_e_invalida(validar):
    validar.s3 = _s3_com_nota("Uma frase só.")
    with pytest.raises(validar.NotaInvalida, match="caracteres"):
        validar.handler({"bucket": "b", "key": "curta.md"}, None)


def test_nota_valida_gera_episode_id_estavel(validar):
    texto = "# Computação em nuvem\n" + "Conteúdo da nota. " * 20
    validar.s3 = _s3_com_nota(texto)
    r1 = validar.handler({"bucket": "b", "key": "Minha Nota.md"}, None)
    validar.s3 = _s3_com_nota(texto)
    r2 = validar.handler({"bucket": "b", "key": "Minha Nota.md"}, None)
    assert r1["episodeId"] == r2["episodeId"] == "minha-nota-abcdef12"
    assert r1["titulo"] == "Computação em nuvem"


# ----------------------------------------------------------------- b. gerar
def test_extrai_json_mesmo_com_texto_em_volta(gerar):
    texto = 'Claro! Aqui está:\n{"titulo": "T", "falas": []}\nEspero que ajude.'
    assert gerar._extrair_json(texto)["titulo"] == "T"


def test_resposta_sem_json_e_roteiro_invalido(gerar):
    with pytest.raises(gerar.RoteiroInvalido):
        gerar._extrair_json("desculpe, não consigo")


@pytest.mark.parametrize("roteiro", [
    {"falas": [{"apresentador": "A", "texto": "oi"}]},                      # só 1 fala
    {"falas": [{"apresentador": "C", "texto": "oi"}, {"apresentador": "A", "texto": "oi"}]},
    {"falas": [{"apresentador": "A", "texto": " "}, {"apresentador": "B", "texto": "oi"}]},
])
def test_roteiros_malformados(gerar, roteiro):
    with pytest.raises(gerar.RoteiroInvalido):
        gerar._validar(roteiro)


def test_roteiro_valido_passa(gerar):
    gerar._validar({"falas": [{"apresentador": "A", "texto": "Olá"},
                              {"apresentador": "B", "texto": "Oi"}]})


# ------------------------------------------------------------ c. sintetizar
def test_texto_curto_fica_inteiro(sintetizar):
    assert sintetizar._trechos("Olá.") == ["Olá."]


def test_texto_longo_respeita_o_limite(sintetizar):
    texto = " ".join(["Esta é uma frase de exemplo para o teste."] * 200)
    partes = sintetizar._trechos(texto)
    assert len(partes) > 1
    assert all(len(p) <= sintetizar.LIMITE for p in partes)
    assert " ".join(partes) == texto


def test_frase_gigante_sem_pontuacao_e_cortada(sintetizar):
    partes = sintetizar._trechos("a" * 6000)
    assert all(len(p) <= sintetizar.LIMITE for p in partes)
    assert "".join(partes) == "a" * 6000


# ------------------------------------------------------------- d. publicar
def test_feed_e_xml_valido_e_escapa_caracteres(publicar):
    ep = {
        "episodeId": "nota-abc", "titulo": "Q&A <ao vivo>", "descricao": "a & b",
        "publicadoEm": "2026-12-12T10:00:00+00:00",
        "audioUrl": "https://exemplo.cloudfront.net/episodios/nota-abc.mp3",
        "tamanhoBytes": 12345,
    }
    xml = publicar._feed([ep])
    raiz = ET.fromstring(xml.encode("utf-8"))
    item = raiz.find("channel/item")
    assert item.find("title").text == "Q&A <ao vivo>"
    assert item.find("enclosure").get("length") == "12345"
    assert raiz.find("channel/title").text == "Notas & Podcast"


def test_handler_mantem_data_original_ao_reprocessar(publicar):
    publicar.tabela.get_item.return_value = {"Item": {"publicadoEm": "2026-01-01T00:00:00+00:00"}}
    publicar.tabela.scan.return_value = {"Items": []}
    publicar.handler({"episodeId": "x", "titulo": "T", "audioKey": "episodios/x.mp3",
                      "tamanhoBytes": 10, "key": "x.md"}, None)
    item = publicar.tabela.put_item.call_args.kwargs["Item"]
    assert item["publicadoEm"] == "2026-01-01T00:00:00+00:00"
    assert item["audioUrl"] == "https://exemplo.cloudfront.net/episodios/x.mp3"
