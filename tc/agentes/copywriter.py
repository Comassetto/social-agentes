"""Agente Copywriter: escreve o texto de um conteúdo do plano aprovado.

Legenda, hashtags, texto da arte, lâminas do carrossel ou cenas do Reels, seguindo as diretrizes da marca e a skill
skills/copywriter. Também refaz o texto quando o Revisor ou o dono pedem ajuste.
"""

import json

from .. import config, llm, skills
from ..modelos import Cena, Lamina, TextoDoConteudo

NOME = "Copywriter"

SISTEMA = """Tu és o Copywriter de uma pequena empresa e escreve o texto de um conteúdo do Instagram que o dono já
aprovou no plano. Segue as diretrizes da marca (tom, palavras, restrições) e a skill abaixo.

O que preencher em cada formato:
- imagem única: legenda, hashtags, titulo_arte (até 8 palavras) e apoio_arte (opcional). laminas e cenas vazias.
- carrossel: legenda curta, hashtags e de 5 a 10 laminas (capa, por que importa, uma ideia por lâmina, resumo e
  chamada). titulo_arte repete o título da capa. cenas vazia.
- reels: legenda, hashtags, titulo_arte (frase da capa) e de 3 a 8 cenas. Cada cena usa o que o negócio tem: uma das
  fotos listadas ou algo simples que o dono consegue filmar. laminas vazia.
- story: titulo_arte (texto da tela, até 15 palavras) e apoio_arte (a ação, curta). Legenda e hashtags vazias, porque
  story publicado pela API não tem legenda. laminas e cenas vazias.

Se vier um pedido de ajuste (do Revisor ou do dono), muda só o que foi pedido e mantém o resto igual."""


def _pedido(d: dict, formato: str, item: dict, fotos: list[dict], anterior: dict | None, ajuste: str | None) -> str:
    partes = [
        f"Formato: {formato}",
        "Conteúdo aprovado no plano:\n" + json.dumps(item, ensure_ascii=False, indent=2),
        "Diretrizes da marca:\n" + json.dumps({k: v for k, v in d.items() if k not in ("logo", "id")},
                                              ensure_ascii=False, indent=2),
        "Fotos do negócio disponíveis: " + ("; ".join(f["descricao"] or f["arquivo"] for f in fotos) if fotos else "nenhuma"),
    ]
    if anterior and ajuste:
        partes.append("Texto anterior:\n" + json.dumps(anterior, ensure_ascii=False, indent=2))
        partes.append(f"Ajuste pedido: {ajuste}")
    return "\n\n".join(partes)


def _limpar(t: TextoDoConteudo, formato: str) -> TextoDoConteudo:
    """Regras do Instagram que o código garante, sem depender do modelo."""
    t.hashtags = [h.strip().lstrip("#").replace(" ", "") for h in t.hashtags if h.strip().lstrip("#")][:5]
    t.legenda = t.legenda.strip()[:2200]
    if formato == "story":
        t.legenda, t.hashtags = "", []
    if formato != "carrossel":
        t.laminas = []
    t.laminas = t.laminas[:10]
    if formato != "reels":
        t.cenas = []
    t.cenas = t.cenas[:8]
    return t


def _texto_de_teste(d: dict, formato: str, item: dict, ajuste: str | None) -> TextoDoConteudo:
    """Resposta pronta do modo de teste, montada com o que está no plano."""
    tema, ideia, chamada = item.get("tema", "Novidade"), item.get("ideia", ""), item.get("chamada", "")
    cidade = (d.get("cidade") or "").split(",")[0].replace(" ", "").lower()
    tags = [t for t in [tema.split()[0].lower() if tema else "", (d.get("segmento") or "").split()[0].lower()
                        if d.get("segmento") else "", cidade] if t]
    nota = f" (ajuste: {ajuste})" if ajuste else ""
    legenda = f"{ideia}{nota}\n\n{chamada.capitalize()}." if formato != "story" else ""
    laminas, cenas = [], []
    if formato == "carrossel":
        laminas = [Lamina(titulo=tema, texto="Arrasta pro lado"), Lamina(titulo="Por que isso importa", texto=ideia),
                   Lamina(titulo="Primeiro passo", texto="O que o cliente faz primeiro."),
                   Lamina(titulo="Segundo passo", texto="O que vem depois."),
                   Lamina(titulo="Resumo", texto="Primeiro passo\nSegundo passo"),
                   Lamina(titulo=chamada.capitalize() or "Fala com a gente", texto="")]
    if formato == "reels":
        cenas = [Cena(o_que_mostrar="Fachada ou balcão", texto_na_tela=tema, duracao_s=3),
                 Cena(o_que_mostrar="O produto de perto", texto_na_tela=ideia[:60], duracao_s=4),
                 Cena(o_que_mostrar="O dono ou a equipe", texto_na_tela=chamada.capitalize(), duracao_s=3)]
    return TextoDoConteudo(legenda=legenda, hashtags=tags if formato != "story" else [], titulo_arte=tema,
                           apoio_arte=chamada.capitalize() if formato == "story" else "", laminas=laminas, cenas=cenas)


def escrever(d: dict, formato: str, item: dict, fotos: list[dict], anterior: dict | None = None,
             ajuste: str | None = None):
    """Devolve (TextoDoConteudo, llm.Chamada)."""
    if config.MODO_TESTE:
        return _limpar(_texto_de_teste(d, formato, item, ajuste), formato), llm.Chamada("modo de teste", None, 0.0)
    texto, chamada = llm.gerar(skills.com_skill(SISTEMA, "copywriter"), _pedido(d, formato, item, fotos, anterior, ajuste),
                               TextoDoConteudo, 0.7)
    return _limpar(texto, formato), chamada
