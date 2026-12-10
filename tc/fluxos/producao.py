"""Fluxo de produção (LangGraph): texto, arte e revisão de cada conteúdo do plano aprovado, semana por semana.

    copywriter -> designer -> arte -> revisor --aprovado--> salvar (o dono vê e aprova)
        ^            ^                  |
        +------------+-----ajustar------+     no máximo 2 voltas; depois vai pro dono com a observação

Quando o Copywriter refaz o texto e o design não mudou, o fluxo pula o Designer e só monta a arte de novo. O pedido de
ajuste do dono entra pelo mesmo grafo, começando no Copywriter, no Designer ou nos dois. O vídeo que o dono manda pro
Reels começa direto na arte. Ao aprovar o plano, a semana 1 entra na fila; as outras semanas entram quando o dono pede.

A produção roda numa fila em segundo plano, um conteúdo por vez, porque o nível gratuito do Gemini tem limite por
minuto. A fila fica no banco (status "na fila"), então um conteúdo que estava na fila volta pra ela se o servidor
reiniciar.
"""

import json
import queue
import threading
import traceback
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .. import artes, banco
from ..agentes import copywriter, designer, revisor

ARQUIVOS = artes.ARQUIVOS
MAX_VOLTAS = 2


class Estado(TypedDict, total=False):
    conteudo_id: int
    thread_id: str
    d: dict
    formato: str
    item: dict
    fotos: list
    texto: dict
    design: dict
    revisao: dict
    arquivos: list
    versao: int
    voltas: int
    video_dono: str
    inicio: str  # copywriter, designer, ambos ou arte
    ajuste_texto: str
    ajuste_arte: str
    referencia: str
    rerender: bool


def _registrar(e: Estado, ator: str, acao: str, chamada=None, detalhe: str | None = None) -> None:
    tema = e["item"].get("tema", "")
    banco.registrar(e["thread_id"], ator, acao, f"{tema}{' · ' + detalhe if detalhe else ''}",
                    chamada.modelo if chamada else None, chamada.tokens if chamada else None,
                    chamada.duracao_s if chamada else None)


def no_copywriter(e: Estado) -> dict:
    ajuste = e.get("ajuste_texto")
    texto, ch = copywriter.escrever(e["d"], e["formato"], e["item"], e["fotos"], e.get("texto"), ajuste)
    _registrar(e, copywriter.NOME, "refez o texto" if ajuste else "escreveu o texto", ch)
    return {"texto": texto.model_dump(), "ajuste_texto": ""}


def no_designer(e: Estado) -> dict:
    ajuste = e.get("ajuste_arte")
    ref = ARQUIVOS / e["referencia"] if e.get("referencia") else None
    dz, ch = designer.desenhar(e["d"], e["formato"], e["item"], e["texto"], e["fotos"],
                               banco.designs_recentes(e["d"]["id"]), e.get("design"), ajuste, ref)
    _registrar(e, designer.NOME, "refez a arte" if ajuste else "escolheu a arte", ch, dz.modelo)
    return {"design": dz.model_dump(), "ajuste_arte": "", "referencia": ""}


def no_arte(e: Estado) -> dict:
    versao = e.get("versao", 0) + 1
    arquivos = artes.renderizar(e["conteudo_id"], e["d"], e["formato"], e["texto"], e["design"], versao,
                                e.get("video_dono"))
    banco.atualizar_conteudo(e["conteudo_id"], texto=e["texto"], design=e["design"], arquivos=arquivos, versao=versao)
    _registrar(e, "Sistema", "montou a arte", None, f"{len(arquivos)} arquivo(s)")
    return {"arquivos": arquivos, "versao": versao, "rerender": False}


def no_revisor(e: Estado) -> dict:
    imagens = [ARQUIVOS / a for a in e["arquivos"] if a.endswith(".jpg")]  # todas as lâminas, na ordem
    rev, ch = revisor.revisar(e["d"], e["formato"], e["item"], e["texto"], e["design"], imagens)
    texto, mudou_arte = revisor.aplicar_correcoes(json.loads(json.dumps(e["texto"])), rev)
    voltas = e.get("voltas", 0)
    saida = {"revisao": rev.model_dump(), "texto": texto, "rerender": mudou_arte}
    detalhe = f"{len(rev.problemas)} problema(s)" if rev.resultado == "ajustar" else None
    _registrar(e, revisor.NOME, "aprovou" if rev.resultado == "aprovado" else "pediu ajuste", ch, detalhe)
    if rev.resultado == "ajustar" and voltas < MAX_VOLTAS:
        def junta(quem):
            return " ".join(f"{p.onde}: {p.correcao}" for p in rev.problemas if p.quem.lower().startswith(quem))
        saida |= {"ajuste_texto": junta("copy"), "ajuste_arte": junta("design"), "voltas": voltas + 1}
        if not saida["ajuste_texto"] and not saida["ajuste_arte"]:
            saida["ajuste_texto"] = " ".join(f"{p.onde}: {p.correcao}" for p in rev.problemas)
    return saida


def no_salvar(e: Estado) -> dict:
    banco.atualizar_conteudo(e["conteudo_id"], texto=e["texto"], design=e["design"], revisao=e.get("revisao"),
                             voltas=e.get("voltas", 0), status="aguardando", erro=None)
    return {}


def _entrada(e: Estado) -> str:
    return {"designer": "designer", "arte": "arte"}.get(e.get("inicio", ""), "copywriter")


def _depois_do_copywriter(e: Estado) -> str:
    return "designer" if not e.get("design") or e.get("ajuste_arte") else "arte"


def _depois_do_revisor(e: Estado) -> str:
    if e.get("ajuste_texto"):
        return "copywriter"
    if e.get("ajuste_arte"):
        return "designer"
    return "arte_final" if e.get("rerender") else "salvar"


def montar():
    g = StateGraph(Estado)
    g.add_node("copywriter", no_copywriter)
    g.add_node("designer", no_designer)
    g.add_node("arte", no_arte)
    g.add_node("revisor", no_revisor)
    g.add_node("arte_final", no_arte)  # remonta a arte depois de uma correção direta do Revisor no texto da arte
    g.add_node("salvar", no_salvar)
    g.add_conditional_edges(START, _entrada, ["copywriter", "designer", "arte"])
    g.add_conditional_edges("copywriter", _depois_do_copywriter, ["designer", "arte"])
    g.add_edge("designer", "arte")
    g.add_conditional_edges("arte", lambda e: "salvar" if e.get("inicio") == "arte" else "revisor", ["revisor", "salvar"])
    g.add_conditional_edges("revisor", _depois_do_revisor, ["copywriter", "designer", "arte_final", "salvar"])
    g.add_edge("arte_final", "salvar")
    g.add_edge("salvar", END)
    return g.compile()


_grafo = montar()


# ---------- a fila ----------

_fila: queue.Queue = queue.Queue()
_trabalhador: threading.Thread | None = None
_trava = threading.Lock()


def _fotos(marca_id: str) -> list[dict]:
    return [{"arquivo": Path(r["arquivo"]).name, "descricao": r["descricao"]} for r in banco.referencias(marca_id, "foto")]


def _produzir(conteudo_id: int) -> None:
    c = banco.conteudo(conteudo_id)
    if not c or c["status"] != "na fila":
        return
    plano = banco.plano(c["plano_id"])
    marca = banco.marca(c["marca_id"])
    pedido = json.loads(c["feedback"]) if c["feedback"] else {}
    banco.atualizar_conteudo(conteudo_id, status="produzindo", erro=None)
    inicio = pedido.get("inicio") or ("copywriter" if not c["texto"] else "ambos")
    estado: Estado = {
        "conteudo_id": conteudo_id, "thread_id": plano["thread_id"], "d": marca["diretrizes"],
        "formato": artes.formato_de(c["planejado"]), "item": c["planejado"], "fotos": _fotos(c["marca_id"]),
        "versao": c["versao"], "voltas": 0, "video_dono": c["video_dono"] or "", "inicio": inicio,
        "referencia": pedido.get("referencia", ""), "arquivos": c["arquivos"],
    }
    if c["texto"]:
        estado["texto"] = c["texto"]
    if c["design"]:
        estado["design"] = c["design"]
    if inicio in ("copywriter", "ambos") and pedido.get("texto"):
        estado["ajuste_texto"] = pedido["texto"]
    if inicio in ("designer", "ambos") and pedido.get("texto"):
        estado["ajuste_arte"] = pedido["texto"]
    if pedido.get("texto"):
        banco.registrar(plano["thread_id"], "Dono da empresa", "pediu ajuste",
                        f'{c["planejado"].get("tema", "")} · {pedido["texto"]}')
    _grafo.invoke(estado)


def _laco() -> None:
    while True:
        conteudo_id = _fila.get()
        try:
            _produzir(conteudo_id)
        except Exception as e:  # noqa: BLE001 — um conteúdo com erro não para a fila
            traceback.print_exc()
            banco.atualizar_conteudo(conteudo_id, status="erro", erro=f"{type(e).__name__}: {str(e)[:300]}")
        finally:
            _fila.task_done()


def iniciar_trabalhador() -> None:
    """Liga a fila e devolve pra ela o que ficou pela metade quando o servidor parou."""
    global _trabalhador
    with _trava:
        if _trabalhador and _trabalhador.is_alive():
            return
        _trabalhador = threading.Thread(target=_laco, name="producao", daemon=True)
        _trabalhador.start()
    for c in banco.conteudos_com_status("produzindo"):
        banco.atualizar_conteudo(c["id"], status="na fila")
    for c in banco.conteudos_com_status("na fila"):
        _fila.put(c["id"])


def semanas_do_plano(plano: dict) -> dict[int, list[tuple[int, dict]]]:
    """Conteúdos do plano por semana: {semana: [(ordem, item)]}."""
    from ..agentes.diretor import datas_do_periodo
    datas = datas_do_periodo(plano["inicio"], plano["semanas"])
    saida: dict[int, list] = {s + 1: [] for s in range(plano["semanas"])}
    for ordem, item in enumerate(plano["conteudo"]["conteudos"]):
        for s in range(plano["semanas"]):
            if datas[7 * s].isoformat() <= item["data"] <= datas[min(7 * s + 6, len(datas) - 1)].isoformat():
                saida[s + 1].append((ordem, item))
    return saida


def produzir_semana(plano_id: int, semana: int) -> int:
    """Põe a semana na fila. Devolve quantos conteúdos entraram."""
    plano = banco.plano(plano_id)
    itens = semanas_do_plano(plano).get(semana, [])
    ids = banco.criar_conteudos(plano_id, plano["marca_id"], semana, itens)
    novos = [i for i in ids if banco.conteudo(i)["status"] == "na fila"]
    if novos:
        banco.registrar(plano["thread_id"], "Sistema", "começou a produção", f"semana {semana}: {len(novos)} conteúdos")
    for i in novos:
        _fila.put(i)
    return len(novos)


def pedir_ajuste(conteudo_id: int, texto: str, alvo: str = "ambos", referencia: str = "") -> None:
    """O dono pediu mudança. `alvo`: copywriter (texto), designer (arte) ou ambos."""
    alvo = alvo if alvo in ("copywriter", "designer", "ambos") else "ambos"
    pedido = {"inicio": alvo, "texto": texto.strip(), "referencia": referencia}
    banco.atualizar_conteudo(conteudo_id, status="na fila", feedback=json.dumps(pedido, ensure_ascii=False), erro=None)
    _fila.put(conteudo_id)


def remontar(conteudo_id: int) -> None:
    """Monta a arte de novo sem chamar os agentes (o dono mandou um vídeo pro Reels)."""
    banco.atualizar_conteudo(conteudo_id, status="na fila", feedback=json.dumps({"inicio": "arte"}), erro=None)
    _fila.put(conteudo_id)


def tentar_de_novo(conteudo_id: int) -> None:
    banco.atualizar_conteudo(conteudo_id, status="na fila", erro=None)
    _fila.put(conteudo_id)
