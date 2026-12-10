"""Fontes externas da pesquisa: vídeos populares (YouTube), notícias (Google Notícias) e pesquisas relacionadas.

Só o servidor MCP chama estas funções; os agentes chegam nelas pelas ferramentas dele.
- YouTube: API oficial (YouTube Data API v3), precisa de YOUTUBE_API_KEY. Sem chave, devolve exemplos marcados.
  Cota grátis de 10 mil unidades por dia; cada busca gasta cerca de 101 (busca + estatísticas).
- Google Notícias: feed RSS público de busca, sem chave.
- Pesquisas relacionadas: sugestões de busca do Google e do YouTube. É um endereço público, mas não documentado:
  se parar de responder, a ferramenta devolve lista vazia e a pesquisa segue sem ela.
"""

import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import httpx

from . import config

CABECALHO = {"User-Agent": "Mozilla/5.0 (pesquisa academica de marketing)"}


def _segundos(iso: str) -> int:
    """PT1H2M3S -> 3723."""
    m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def videos_populares(termo: str, dias: int = 30, limite: int = 8) -> list[dict]:
    """Vídeos mais vistos no Brasil sobre o termo, publicados nos últimos `dias`."""
    if not config.YOUTUBE_API_KEY:
        busca = f"https://www.youtube.com/results?search_query={quote_plus(termo)}"
        return [{"titulo": f"[exemplo do modo de teste] vídeo popular sobre {termo} {i}", "canal": "canal de exemplo",
                 "publicado": datetime.now().date().isoformat(), "visualizacoes": 10000 * (4 - i), "curto": i == 1,
                 "link": busca, "miniatura": ""} for i in (1, 2, 3)]
    depois = (datetime.now(timezone.utc) - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = httpx.get("https://www.googleapis.com/youtube/v3/search", timeout=20, params={
        "part": "snippet", "q": termo, "type": "video", "order": "viewCount", "publishedAfter": depois,
        "regionCode": "BR", "relevanceLanguage": "pt", "maxResults": limite, "key": config.YOUTUBE_API_KEY})
    r.raise_for_status()
    itens = [i for i in r.json().get("items", []) if i.get("id", {}).get("videoId")]
    if not itens:
        return []
    ids = ",".join(i["id"]["videoId"] for i in itens)
    r2 = httpx.get("https://www.googleapis.com/youtube/v3/videos", timeout=20, params={
        "part": "statistics,contentDetails", "id": ids, "key": config.YOUTUBE_API_KEY})
    r2.raise_for_status()
    extra = {v["id"]: v for v in r2.json().get("items", [])}
    videos = []
    for i in itens:
        vid, sn = i["id"]["videoId"], i["snippet"]
        e = extra.get(vid, {})
        videos.append({
            "titulo": html.unescape(sn.get("title", "")), "canal": html.unescape(sn.get("channelTitle", "")),
            "publicado": sn.get("publishedAt", "")[:10],
            "visualizacoes": int(e.get("statistics", {}).get("viewCount", 0)),
            "curto": 0 < _segundos(e.get("contentDetails", {}).get("duration", "")) <= 180,
            "link": f"https://www.youtube.com/watch?v={vid}",
            "miniatura": sn.get("thumbnails", {}).get("medium", {}).get("url", ""),
        })
    return sorted(videos, key=lambda v: v["visualizacoes"], reverse=True)


def noticias(termo: str, dias: int = 7, limite: int = 8) -> list[dict]:
    """Notícias em português do Brasil sobre o termo, dos últimos `dias`, da busca do Google Notícias."""
    r = httpx.get("https://news.google.com/rss/search", timeout=20, follow_redirects=True, headers=CABECALHO,
                  params={"q": f"{termo} when:{dias}d", "hl": "pt-BR", "gl": "BR", "ceid": "BR:pt-419"})
    r.raise_for_status()
    itens = []
    for it in ET.fromstring(r.content).iter("item"):
        fonte = (it.findtext("source") or "").strip()
        titulo = (it.findtext("title") or "").strip()
        if fonte and titulo.endswith(f" - {fonte}"):
            titulo = titulo[: -len(fonte) - 3]
        try:
            data = parsedate_to_datetime(it.findtext("pubDate") or "").date().isoformat()
        except (TypeError, ValueError):
            data = ""
        itens.append({"titulo": titulo, "fonte": fonte, "data": data, "link": (it.findtext("link") or "").strip()})
    return sorted(itens, key=lambda n: n["data"], reverse=True)[:limite]


def pesquisas_relacionadas(termo: str, limite: int = 10) -> list[str]:
    """O que as pessoas buscam junto com o termo, no Google e no YouTube."""
    vistos, saida = {termo.lower()}, []
    for extra in ({}, {"ds": "yt"}):
        try:
            r = httpx.get("https://suggestqueries.google.com/complete/search", timeout=10, headers=CABECALHO,
                          params={"client": "firefox", "hl": "pt-BR", "gl": "br", "ie": "utf-8", "oe": "utf-8",
                                  "q": termo, **extra})
            r.raise_for_status()
            for s in r.json()[1]:
                if s.lower() not in vistos:
                    vistos.add(s.lower())
                    saida.append(s)
        except (httpx.HTTPError, ValueError, IndexError):
            continue
    return saida[:limite]
