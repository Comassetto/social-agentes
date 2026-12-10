"""Servidor MCP da plataforma (seção 3.6 do TC). Roda como processo à parte, por stdio:

    .venv\\Scripts\\python -m tc.mcp_servidor

Os agentes que decidem o que consultar (Pesquisa e Analista) só chegam às fontes externas, ao histórico e
aos números do Instagram por estas ferramentas. As ferramentas do Instagram só leem: quem publica é o agendador do
sistema (tc/publicador.py), nunca um agente. Nada aqui pode escrever em stdout: o stdout é o canal do protocolo.
"""

import json
import logging

from mcp.server.mcpserver import MCPServer

from . import banco, buffer, fontes, instagram

logging.getLogger("httpx").setLevel(logging.WARNING)  # sem uma linha por busca no terminal
mcp = MCPServer("tc-marketing")


def _json(funcao, *args) -> str:
    try:
        return json.dumps(funcao(*args), ensure_ascii=False)
    except Exception as e:  # noqa: BLE001 — o agente recebe o erro e segue com as outras fontes
        return json.dumps({"erro": f"{type(e).__name__}: {str(e)[:200]}"}, ensure_ascii=False)


@mcp.tool()
def buscar_videos_populares(termo: str, dias: int = 30) -> str:
    """Vídeos mais vistos do YouTube no Brasil sobre o termo, publicados nos últimos `dias` (padrão 30).
    Devolve título, canal, data, visualizações, se é vídeo curto (até 3 min) e link."""
    return _json(fontes.videos_populares, termo, max(1, min(dias, 90)))


@mcp.tool()
def buscar_noticias(termo: str, dias: int = 7) -> str:
    """Notícias recentes em português sobre o termo (Google Notícias), dos últimos `dias` (padrão 7).
    Devolve título, fonte, data e link."""
    return _json(fontes.noticias, termo, max(1, min(dias, 30)))


@mcp.tool()
def pesquisas_relacionadas(termo: str) -> str:
    """O que as pessoas buscam junto com o termo no Google e no YouTube (sugestões de busca)."""
    return _json(fontes.pesquisas_relacionadas, termo)


@mcp.tool()
def consultar_historico(marca_id: str) -> str:
    """Conteúdos já aprovados da marca (data, tipo, tema), pra não repetir assunto."""
    return _json(banco.historico, marca_id)


def _conexao(marca_id: str) -> dict:
    con = banco.conexao(marca_id)
    if not con:
        raise RuntimeError("o Instagram deste negócio não está ligado")
    return con


def _perfil(marca_id: str) -> dict:
    con = _conexao(marca_id)
    if con["token"] == buffer.MARCADOR:  # o Buffer não informa seguidores
        return {"username": con["usuario"], "name": con["nome"], "observacao": "seguidores não disponíveis pelo Buffer"}
    p = instagram.perfil(con["token"])
    return {k: p.get(k) for k in ("username", "name", "followers_count", "media_count", "account_type")}


NOMES_META = {"reach": "alcance", "views": "visualizacoes", "likes": "curtidas", "comments": "comentarios",
              "saved": "salvamentos", "shares": "compartilhamentos"}


def _metricas(marca_id: str, quantidade: int) -> list[dict]:
    con = _conexao(marca_id)
    if con["token"] == buffer.MARCADOR:
        return buffer.posts_com_metricas(con["ig_user_id"], quantidade)
    saida = []
    for m in instagram.posts_recentes(con["ig_user_id"], con["token"], quantidade):
        reels = m.get("media_product_type") == "REELS"
        brutas = instagram.metricas(m["id"], con["token"], reels)
        formato = "reels" if reels else ("carrossel" if m.get("media_type") == "CAROUSEL_ALBUM" else "imagem única")
        saida.append({"publicado_em": (m.get("timestamp") or "")[:19], "formato": formato,
                      "legenda": (m.get("caption") or "")[:160], "link": m.get("permalink"),
                      "metricas": {NOMES_META[k]: v for k, v in brutas.items() if k in NOMES_META}})
    return saida


@mcp.tool()
def perfil_instagram(marca_id: str) -> str:
    """Perfil do Instagram ligado ao negócio: usuário, nome, seguidores e quantidade de posts."""
    return _json(_perfil, marca_id)


@mcp.tool()
def metricas_dos_posts(marca_id: str, quantidade: int = 12) -> str:
    """Os posts mais recentes do Instagram do negócio (até 30) com alcance, curtidas, comentários, salvamentos,
    compartilhamentos e visualizações."""
    return _json(_metricas, marca_id, max(1, min(quantidade, 30)))


if __name__ == "__main__":
    banco.iniciar()
    mcp.run()  # stdio
