"""Conector com o Instagram pelo Buffer (API GraphQL, plano grátis).

Caminho escolhido em 24/11/2026 no lugar do app próprio na Meta: o Buffer já tem a aprovação da Meta, e a conta
profissional se liga nele pelo login do Instagram, sem página do Facebook. A chave (BUFFER_API_KEY) fica só no .env.

O Buffer baixa a mídia de um link público, então o túnel (tc/link_publico.py) continua. Quem cuida do horário segue
sendo o agendador do sistema: na hora, o post vai com "shareNow" e o código espera o Buffer dizer que saiu.
"""

import time
from datetime import datetime

import httpx

from . import config

API = "https://api.buffer.com"
MARCADOR = "buffer"  # no lugar do token, na tabela conexoes: diz que a conta publica por aqui

CRIAR = """mutation Criar($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess { post { id status } }
    ... on MutationError { message }
  }
}"""
LER = """query Ler($id: PostId!) {
  post(input: {id: $id}) { id status externalLink error { message } }
}"""
CONTAS = "query { account { organizations { id name } } }"
CANAIS = """query Canais($org: OrganizationId!) {
  channels(input: {organizationId: $org}) { id name displayName service avatar isQueuePaused }
}"""


class ErroBuffer(RuntimeError):
    pass


class FormatoRecusado(ErroBuffer):
    """O Buffer recusou o pedido na validação: nada foi criado."""


class AindaEnviando(ErroBuffer):
    """O post foi aceito, mas o Buffer não confirmou a tempo. Não pode ser criado de novo sem conferir."""


def tem_chave() -> bool:
    return bool(config.BUFFER_API_KEY)


def _pedir(consulta: str, **variaveis) -> dict:
    if not tem_chave():
        raise ErroBuffer("Falta a chave do Buffer no arquivo .env (BUFFER_API_KEY).")
    try:
        r = httpx.post(API, json={"query": consulta, "variables": variaveis}, timeout=60,
                       headers={"Authorization": f"Bearer {config.BUFFER_API_KEY}"})
    except httpx.HTTPError as e:
        raise ErroBuffer(f"Sem resposta do Buffer ({type(e).__name__}).") from e
    try:
        dados = r.json()
    except ValueError:
        dados = {}
    if r.status_code == 401:
        raise ErroBuffer("O Buffer não aceitou a chave. Confere a BUFFER_API_KEY no .env.")
    if r.status_code == 429:
        raise ErroBuffer("O Buffer pediu pra esperar (limite de pedidos).")
    if r.status_code >= 400 or dados.get("errors"):
        erros = dados.get("errors") or [{}]
        raise ErroBuffer(f"O Buffer recusou: {erros[0].get('message') or r.status_code}")
    return dados.get("data") or {}


def canais_instagram() -> list[dict]:
    """Contas do Instagram ligadas no Buffer: id do canal, usuário, nome e foto."""
    saida = []
    for org in (_pedir(CONTAS).get("account") or {}).get("organizations") or []:
        for c in _pedir(CANAIS, org=org["id"]).get("channels") or []:
            if c.get("service") == "instagram":
                saida.append({"id": c["id"], "usuario": (c.get("name") or "").lstrip("@"),
                              "nome": c.get("displayName") or "", "foto": c.get("avatar") or ""})
    return saida


# ---------- métricas ----------

POSTS = """query Posts($org: OrganizationId!, $canais: [ChannelId!], $n: Int!) {
  posts(first: $n, input: {organizationId: $org, filter: {channelIds: $canais, status: [sent]},
                           sort: [{field: dueAt, direction: desc}]}) {
    edges { node { id sentAt text externalLink metricsUpdatedAt assets { __typename }
      metadata { ... on InstagramPostMetadata { type } } metrics { type value } } }
  }
}"""
NOMES = {"reach": "alcance", "views": "visualizacoes", "reactions": "curtidas", "likes": "curtidas",
         "comments": "comentarios", "saves": "salvamentos", "shares": "compartilhamentos",
         "averageTimeWatched": "tempo_medio_s"}


def _local(iso: str | None) -> str:
    if not iso:
        return ""
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def posts_com_metricas(canal: str, quantidade: int = 12) -> list[dict]:
    """Posts já publicados na conta, do mais novo pro mais antigo, com as métricas que o Buffer leu (inclusive os
    que não saíram por ele). As datas vêm em UTC e saem no horário do PC."""
    saida = []
    for org in (_pedir(CONTAS).get("account") or {}).get("organizations") or []:
        dados = _pedir(POSTS, org=org["id"], canais=[canal], n=max(1, min(quantidade, 50)))
        for e in (dados.get("posts") or {}).get("edges") or []:
            p = e["node"]
            formato = {"reel": "reels", "post": "carrossel" if len(p.get("assets") or []) > 1 else "imagem única"}
            tipo = (p.get("metadata") or {}).get("type") or ""
            saida.append({"publicado_em": _local(p.get("sentAt")), "formato": formato.get(tipo, tipo or "post"),
                          "legenda": (p.get("text") or "")[:160], "link": p.get("externalLink") or "",
                          "lido_em": _local(p.get("metricsUpdatedAt")),
                          "metricas": {NOMES[m["type"]]: m["value"] for m in p.get("metrics") or []
                                       if m["type"] in NOMES}})
    return sorted(saida, key=lambda p: p["publicado_em"], reverse=True)[:quantidade]


# ---------- publicação ----------

def _criar(canal: str, tipo: str, assets: list[dict], legenda: str) -> str:
    entrada = {"channelId": canal, "schedulingType": "automatic", "mode": "shareNow", "assets": assets,
               "metadata": {"instagram": {"type": tipo, "shouldShareToFeed": tipo != "story"}}}
    if legenda and tipo != "story":
        entrada["text"] = legenda
    r = _pedir(CRIAR, input=entrada).get("createPost") or {}
    if r.get("post"):
        return r["post"]["id"]
    classe = FormatoRecusado if r.get("__typename") == "InvalidInputError" else ErroBuffer
    raise classe(f"O Buffer recusou: {r.get('message') or r.get('__typename') or 'sem motivo'}")


def criar(canal: str, formato: str, urls: list[str], legenda: str) -> str:
    """Manda o conteúdo pro Buffer publicar agora. Devolve o id do post no Buffer."""
    imagens = [{"image": {"url": u}} for u in urls]
    if formato == "story":
        return _criar(canal, "story", imagens[:1], "")
    if formato == "reels":  # urls = [capa, vídeo]; o Buffer não aceita capa própria, e o vídeo já abre com ela
        return _criar(canal, "reel", [{"video": {"url": urls[1]}}], legenda)
    if formato == "carrossel" and len(urls) > 1:
        try:
            return _criar(canal, "carousel", imagens[:10], legenda)
        except FormatoRecusado:  # validação: nada foi criado, dá pra mandar como post de várias imagens
            return _criar(canal, "post", imagens[:10], legenda)
    return _criar(canal, "post", imagens[:1], legenda)


def situacao(post_id: str) -> dict:
    """{"status": scheduled|sending|sent|error|..., "link": str, "erro": str}"""
    p = _pedir(LER, id=post_id).get("post") or {}
    return {"status": p.get("status"), "link": p.get("externalLink") or "",
            "erro": (p.get("error") or {}).get("message") or ""}


def esperar(post_id: str, limite_s: int = 600, pausa_s: float = 8) -> str:
    """Espera o post sair e devolve o link. Poucos pedidos: o plano grátis dá 150 a cada 15 minutos."""
    fim = time.monotonic() + limite_s
    while True:
        s = situacao(post_id)
        if s["status"] == "sent":
            return s["link"]
        if s["status"] == "error":
            raise ErroBuffer(f"O Instagram recusou o post: {s['erro'] or 'sem motivo'}")
        if time.monotonic() >= fim:
            raise AindaEnviando("O Buffer aceitou o post, mas ainda não confirmou que saiu. Olha o perfil e tenta de "
                                "novo: o sistema confere antes e não publica repetido.")
        time.sleep(pausa_s)
