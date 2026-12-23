"""Lambda d: grava o episódio no DynamoDB e recria o feed.xml (RSS)."""
import os
from datetime import datetime, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape, quoteattr

import boto3

s3 = boto3.client("s3")
tabela = boto3.resource("dynamodb").Table(os.environ["TABELA"])

FEED_BUCKET = os.environ["FEED_BUCKET"]
CDN = os.environ["CDN_URL"].rstrip("/")
E = os.environ


def _todos_os_episodios():
    itens, kwargs = [], {}
    while True:
        r = tabela.scan(**kwargs)
        itens += r["Items"]
        if "LastEvaluatedKey" not in r:
            break
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    return sorted(itens, key=lambda i: i["publicadoEm"], reverse=True)


def _item_rss(ep):
    data = datetime.fromisoformat(ep["publicadoEm"])
    return f"""    <item>
      <title>{escape(ep['titulo'])}</title>
      <description>{escape(ep.get('descricao', ''))}</description>
      <guid isPermaLink="false">{escape(ep['episodeId'])}</guid>
      <pubDate>{format_datetime(data)}</pubDate>
      <enclosure url={quoteattr(ep['audioUrl'])} length="{int(ep['tamanhoBytes'])}" type="audio/mpeg"/>
      <itunes:explicit>false</itunes:explicit>
    </item>"""


def _feed(episodios):
    itens = "\n".join(_item_rss(ep) for ep in episodios)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{escape(E['PODCAST_TITULO'])}</title>
    <link>{escape(E['PODCAST_SITE'])}</link>
    <description>{escape(E['PODCAST_DESCRICAO'])}</description>
    <language>pt-br</language>
    <atom:link href="{CDN}/feed.xml" rel="self" type="application/rss+xml"/>
    <itunes:author>{escape(E['PODCAST_AUTOR'])}</itunes:author>
    <itunes:owner>
      <itunes:name>{escape(E['PODCAST_AUTOR'])}</itunes:name>
      <itunes:email>{escape(E['PODCAST_EMAIL'])}</itunes:email>
    </itunes:owner>
    <itunes:image href="{CDN}/capa.jpg"/>
    <itunes:category text={quoteattr(E['PODCAST_CATEGORIA'])}/>
    <itunes:explicit>false</itunes:explicit>
{itens}
  </channel>
</rss>
"""


def handler(event, context):
    existente = tabela.get_item(Key={"episodeId": event["episodeId"]}).get("Item")
    publicado_em = (existente or {}).get("publicadoEm") or \
        datetime.now(timezone.utc).isoformat(timespec="seconds")

    tabela.put_item(Item={
        "episodeId": event["episodeId"],
        "titulo": event["titulo"],
        "descricao": event.get("descricao", ""),
        "publicadoEm": publicado_em,  # reprocessar não muda a data
        "audioKey": event["audioKey"],
        "audioUrl": f"{CDN}/{event['audioKey']}",
        "tamanhoBytes": event["tamanhoBytes"],
        "notaKey": event["key"],
    })

    s3.put_object(
        Bucket=FEED_BUCKET, Key="feed.xml",
        Body=_feed(_todos_os_episodios()).encode("utf-8"),
        ContentType="application/rss+xml; charset=utf-8",
    )
    return {"episodeId": event["episodeId"], "audioUrl": f"{CDN}/{event['audioKey']}"}
