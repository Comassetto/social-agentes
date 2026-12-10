"""Fluxo de planejamento (LangGraph), de 1 a 4 semanas de posts e stories.

carregar_contexto -> pesquisa -> diretor -> salvar_plano -> aprovacao --aprovar--> fim
                                    ^                          |
                                    +----ajustar ou refazer----+

A Pesquisa roda uma vez por planejamento, com o que o dono pediu pra pesquisar; ajuste e refazer voltam só pro
Diretor. O nó `aprovacao` para o fluxo com `interrupt()` e espera a decisão do dono, que chega pela interface web
(`decidir`). O estado fica salvo no SQLite (dados/fluxos.db), então a decisão pode vir horas depois, até com o
servidor reiniciado no meio.
"""

import sqlite3
import threading
import uuid
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .. import banco, config
from ..agentes import diretor, pesquisa

STATUS = {"aprovar": "aprovado", "ajustar": "ajuste pedido", "refazer": "refeito"}


class Estado(TypedDict, total=False):
    marca_id: str
    inicio: str
    semanas: int
    pedido: dict  # o que o dono preencheu: termos, ideias
    thread_id: str
    diretrizes: dict
    historico: list
    relatorio: dict | None  # o último do Analista, se houver
    pesquisa: dict
    pesquisa_id: int
    plano: dict
    plano_id: int
    versao: int
    decisao: str
    feedback: str


def termos_do_pedido(texto: str) -> list[str]:
    return [t.strip() for t in (texto or "").replace("\n", ",").split(",") if t.strip()][:6]


def carregar_contexto(e: Estado) -> dict:
    m = banco.marca(e["marca_id"])
    ultimos = banco.relatorios(e["marca_id"], 1)
    relatorio = _resumo_do_relatorio(ultimos[0]) if ultimos else None
    return {"diretrizes": m["diretrizes"], "historico": banco.historico(e["marca_id"]), "versao": 0, "relatorio": relatorio}


def _resumo_do_relatorio(r: dict) -> dict:
    """O que o Diretor precisa do relatório: a leitura e os posts citados, sem a lista inteira."""
    res, posts = r["resultado"], {p["n"]: p for p in r["dados"]["posts"]}

    def post(n: int) -> dict | None:
        return {k: posts[n][k] for k in ("publicado_em", "formato", "legenda")} if n in posts else None

    return {"semana": f'{r["inicio"]} a {r["fim"]}', "resumo": res["resumo"], "limites": res["limites"],
            "melhor_post": post(r["dados"]["melhor"]), "pior_post": post(r["dados"]["pior"]), "recomendacoes": res["recomendacoes"]}


def no_pesquisa(e: Estado) -> dict:
    termos = termos_do_pedido(e["pedido"].get("termos", ""))
    resultado, brutos, chamada, consultas = pesquisa.pesquisar(e["diretrizes"], termos)
    pid = banco.salvar_pesquisa(e["marca_id"], e["thread_id"], termos, resultado.model_dump(), brutos)
    banco.registrar(e["thread_id"], pesquisa.NOME, "pesquisou", f"{consultas} consultas pelo MCP",
                    chamada.modelo, chamada.tokens, chamada.duracao_s)
    return {"pesquisa": resultado.model_dump(), "pesquisa_id": pid}


def no_diretor(e: Estado) -> dict:
    versao = e["versao"] + 1
    ajustar, refazer = e.get("decisao") == "ajustar", e.get("decisao") == "refazer"
    plano, chamada = diretor.planejar(
        e["diretrizes"], e["inicio"], e["semanas"], e["pedido"], e.get("pesquisa"), e["historico"], versao,
        anterior=e.get("plano") if ajustar else None, ajuste=e.get("feedback") if ajustar else None,
        descartado=e.get("plano") if refazer else None,
        relatorio=e.get("relatorio"),
    )
    n_posts = sum(c.tipo == "post" for c in plano.conteudos)
    banco.registrar(e["thread_id"], diretor.NOME, "gerou o plano",
                    f"versão {versao}: {n_posts} posts e {len(plano.conteudos) - n_posts} stories",
                    chamada.modelo, chamada.tokens, chamada.duracao_s)
    return {"plano": plano.model_dump(), "versao": versao}


def salvar_plano(e: Estado) -> dict:
    return {"plano_id": banco.salvar_plano(e["marca_id"], e["thread_id"], e["inicio"], e["semanas"], e["pedido"],
                                           e.get("pesquisa_id"), e["versao"], e["plano"])}


def aprovacao(e: Estado) -> dict:
    resposta = interrupt({"plano_id": e["plano_id"]})
    decisao, feedback = resposta["decisao"], (resposta.get("feedback") or "").strip()
    banco.decidir(e["plano_id"], STATUS[decisao], feedback)
    banco.registrar(e["thread_id"], "Dono da empresa", STATUS[decisao], feedback or None)
    return {"decisao": decisao, "feedback": feedback}


def _depois_da_aprovacao(e: Estado) -> str:
    return END if e["decisao"] == "aprovar" else "diretor"


def montar(checkpointer):
    g = StateGraph(Estado)
    g.add_node("carregar_contexto", carregar_contexto)
    g.add_node("pesquisa", no_pesquisa)
    g.add_node("diretor", no_diretor)
    g.add_node("salvar_plano", salvar_plano)
    g.add_node("aprovacao", aprovacao)
    g.add_edge(START, "carregar_contexto")
    g.add_edge("carregar_contexto", "pesquisa")
    g.add_edge("pesquisa", "diretor")
    g.add_edge("diretor", "salvar_plano")
    g.add_edge("salvar_plano", "aprovacao")
    g.add_conditional_edges("aprovacao", _depois_da_aprovacao, ["diretor", END])
    return g.compile(checkpointer=checkpointer)


_grafo = None
_trava = threading.Lock()  # um fluxo andando por vez: basta pra um dono aprovando


def _g():
    global _grafo
    if _grafo is None:
        config.DADOS.mkdir(exist_ok=True)
        _grafo = montar(SqliteSaver(sqlite3.connect(config.FLUXOS, check_same_thread=False)))
    return _grafo


def _cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def iniciar(marca_id: str, inicio: str, semanas: int, termos: str, ideias: str) -> int:
    """Começa um planejamento e roda até a primeira aprovação. Devolve o id do plano gerado."""
    thread_id = f"planejamento-{marca_id}-{inicio}-{uuid.uuid4().hex[:6]}"
    entrada = {"marca_id": marca_id, "inicio": inicio, "semanas": max(1, min(semanas, 4)), "thread_id": thread_id,
               "pedido": {"termos": termos.strip(), "ideias": ideias.strip()}}
    with _trava:
        _g().invoke(entrada, _cfg(thread_id))
        return _g().get_state(_cfg(thread_id)).values["plano_id"]


def decidir(thread_id: str, decisao: str, feedback: str = "") -> int:
    """Retoma o fluxo parado na aprovação. Devolve o id do plano atual (o novo, se houve ajuste)."""
    if decisao not in STATUS:
        raise ValueError(f"decisão inválida: {decisao}")
    with _trava:
        _g().invoke(Command(resume={"decisao": decisao, "feedback": feedback}), _cfg(thread_id))
        return _g().get_state(_cfg(thread_id)).values["plano_id"]


def esperando(thread_id: str) -> int | None:
    """Id do plano que está esperando aprovação nesse fluxo, ou None se o fluxo não está parado."""
    estado = _g().get_state(_cfg(thread_id))
    return estado.values.get("plano_id") if estado.next == ("aprovacao",) else None
