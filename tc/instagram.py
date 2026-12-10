"""Conector com o Instagram: API do Instagram com login do Instagram (sem página do Facebook).

A conta precisa ser profissional (Empresa ou Criador de conteúdo). O app é criado na Meta for Developers com o caso de
uso "Gerenciar mensagens e conteúdo no Instagram". Enquanto o app está em desenvolvimento, ele só funciona com contas
que têm papel no app (testador), o que basta pro TC e dispensa a análise da Meta.

Duas formas de ligar a conta, as duas na tela Meu negócio:
1. Login do Instagram (OAuth): precisa de IG_APP_ID e IG_APP_SECRET no .env e do endereço de retorno cadastrado no app.
2. Token gerado no painel do app ("Gerar token"), colado na tela. Serve quando o endereço de retorno local não é aceito.

O token de longa duração vale 60 dias e o agendador renova sozinho quando faltam menos de 10 dias.
Publicação: cria o contêiner de mídia, espera o Instagram processar e publica. A API não agenda post orgânico, então
quem cuida do horário é o agendador do sistema (tc/publicador.py).
"""

import time
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx

from . import config

GRAPH = "https://graph.instagram.com"
ESCOPOS = "instagram_business_basic,instagram_business_content_publish,instagram_business_manage_insights"


class ErroInstagram(RuntimeError):
    pass


def _url(caminho: str) -> str:
    return f"{GRAPH}/{config.IG_API_VERSAO}/{caminho.lstrip('/')}"


def _pedir(metodo: str, url: str, **kw) -> dict:
    try:
        r = httpx.request(metodo, url, timeout=60, **kw)
    except httpx.HTTPError as e:
        raise ErroInstagram(f"Sem resposta do Instagram ({type(e).__name__}).") from e
    try:
        dados = r.json()
    except ValueError:
        dados = {}
    if r.status_code >= 400 or "error" in dados:
        erro = dados.get("error") if isinstance(dados.get("error"), dict) else {}
        msg = erro.get("error_user_msg") or erro.get("message") or dados.get("error_message") or r.text[:200]
        raise ErroInstagram(f"O Instagram recusou: {msg}")
    return dados


def _expira(segundos) -> str | None:
    return (datetime.now() + timedelta(seconds=int(segundos))).isoformat(timespec="seconds") if segundos else None


# ---------- conexão ----------

def tem_app() -> bool:
    return bool(config.IG_APP_ID and config.IG_APP_SECRET)


def url_de_login(estado: str) -> str:
    return "https://www.instagram.com/oauth/authorize?" + urlencode({
        "client_id": config.IG_APP_ID, "redirect_uri": config.IG_REDIRECT_URI, "response_type": "code",
        "scope": ESCOPOS, "state": estado, "enable_fb_login": "0", "force_reauth": "true"})


def trocar_codigo(codigo: str) -> str:
    """Código do login -> token de curta duração."""
    dados = _pedir("POST", "https://api.instagram.com/oauth/access_token", data={
        "client_id": config.IG_APP_ID, "client_secret": config.IG_APP_SECRET, "grant_type": "authorization_code",
        "redirect_uri": config.IG_REDIRECT_URI, "code": codigo.split("#")[0]})
    if isinstance(dados.get("data"), list) and dados["data"]:
        dados = dados["data"][0]
    return dados["access_token"]


def token_longo(curto: str) -> tuple[str, str | None]:
    dados = _pedir("GET", f"{GRAPH}/access_token", params={
        "grant_type": "ig_exchange_token", "client_secret": config.IG_APP_SECRET, "access_token": curto})
    return dados["access_token"], _expira(dados.get("expires_in"))


def renovar(token: str) -> tuple[str, str | None]:
    dados = _pedir("GET", f"{GRAPH}/refresh_access_token", params={"grant_type": "ig_refresh_token", "access_token": token})
    return dados["access_token"], _expira(dados.get("expires_in"))


def perfil(token: str) -> dict:
    return _pedir("GET", _url("me"), params={
        "fields": "user_id,username,name,profile_picture_url,followers_count,media_count,account_type",
        "access_token": token})


def preparar_token(token: str) -> tuple[str, str | None, dict]:
    """Recebe um token (do login ou colado), troca pelo de longa duração quando dá e lê o perfil.
    Devolve (token, expira_em, perfil)."""
    token, expira = token.strip(), None
    if tem_app():
        try:
            token, expira = token_longo(token)
        except ErroInstagram:
            pass  # o token do painel já vem de longa duração
    if not expira:
        try:
            token, expira = renovar(token)  # confirma que é de longa duração e descobre a validade
        except ErroInstagram:
            expira = _expira(60 * 86400)
    return token, expira, perfil(token)


# ---------- publicação ----------

def _conteiner(ig_id: str, token: str, **params) -> str:
    return _pedir("POST", _url(f"{ig_id}/media"), data={**params, "access_token": token})["id"]


def _esperar(conteiner: str, token: str, limite_s: int = 600) -> None:
    """Espera o Instagram baixar e processar a mídia. Vídeo pode levar alguns minutos."""
    fim = time.monotonic() + limite_s
    while time.monotonic() < fim:
        dados = _pedir("GET", _url(conteiner), params={"fields": "status_code,status", "access_token": token})
        estado = dados.get("status_code")
        if estado in ("FINISHED", "PUBLISHED"):
            return
        if estado in ("ERROR", "EXPIRED"):
            raise ErroInstagram(f"O Instagram não conseguiu processar a mídia ({dados.get('status') or estado}).")
        time.sleep(5)
    raise ErroInstagram("O Instagram demorou demais pra processar a mídia.")


def _publicar(ig_id: str, token: str, conteiner: str) -> str:
    _esperar(conteiner, token)
    return _pedir("POST", _url(f"{ig_id}/media_publish"), data={"creation_id": conteiner, "access_token": token})["id"]


def link(media_id: str, token: str) -> str:
    try:
        return _pedir("GET", _url(media_id), params={"fields": "permalink", "access_token": token}).get("permalink", "")
    except ErroInstagram:
        return ""


def publicar_imagem(ig_id: str, token: str, url: str, legenda: str) -> str:
    return _publicar(ig_id, token, _conteiner(ig_id, token, image_url=url, caption=legenda))


def publicar_carrossel(ig_id: str, token: str, urls: list[str], legenda: str) -> str:
    filhos = [_conteiner(ig_id, token, image_url=u, is_carousel_item="true") for u in urls[:10]]
    for f in filhos:
        _esperar(f, token)
    return _publicar(ig_id, token, _conteiner(ig_id, token, media_type="CAROUSEL", children=",".join(filhos),
                                              caption=legenda))


def publicar_story(ig_id: str, token: str, url: str) -> str:
    return _publicar(ig_id, token, _conteiner(ig_id, token, media_type="STORIES", image_url=url))


def publicar_reels(ig_id: str, token: str, video_url: str, capa_url: str, legenda: str) -> str:
    return _publicar(ig_id, token, _conteiner(ig_id, token, media_type="REELS", video_url=video_url, cover_url=capa_url,
                                              caption=legenda, share_to_feed="true"))


# ---------- leitura (ferramentas do MCP pro Analista) ----------

def posts_recentes(ig_id: str, token: str, limite: int = 12) -> list[dict]:
    dados = _pedir("GET", _url(f"{ig_id}/media"), params={
        "fields": "id,caption,media_type,media_product_type,timestamp,permalink,like_count,comments_count",
        "limit": max(1, min(limite, 50)), "access_token": token})
    return dados.get("data", [])


def metricas(media_id: str, token: str, reels: bool = False) -> dict:
    """Métricas de um post. Se a Meta recusar alguma métrica, tenta de novo com as básicas."""
    tentativas = [
        "reach,views,likes,comments,saved,shares,total_interactions" + (",ig_reels_avg_watch_time" if reels else ""),
        "reach,likes,comments,saved,shares",
    ]
    for metricas_pedidas in tentativas:
        try:
            dados = _pedir("GET", _url(f"{media_id}/insights"), params={"metric": metricas_pedidas, "access_token": token})
            return {m["name"]: (m.get("values") or [{}])[0].get("value", m.get("total_value", {}).get("value"))
                    for m in dados.get("data", [])}
        except ErroInstagram as e:
            erro = str(e)
    return {"erro": erro}
