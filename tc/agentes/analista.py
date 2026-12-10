"""Agente Analista: lê os números do Instagram do negócio e faz o relatório da semana, quando o dono clica no botão.

Como a Pesquisa, ele decide o que consultar e só chega aos dados pelo servidor MCP (perfil, métricas e histórico).
As contas (totais, médias por formato, taxa de engajamento) são feitas no código: o modelo lê e interpreta, não soma.
O melhor e o pior conteúdo também saem do código, pela taxa de engajamento; o modelo só explica os números deles.
"""

import asyncio
import json
import sys
from datetime import date, datetime, timedelta

from google.genai import types
from mcp import ClientSession
from mcp.client.stdio import stdio_client

from .. import config, llm, skills
from ..modelos import RelatorioSemanal
from .pesquisa import _servidor, _texto

NOME = "Analista"
FERRAMENTAS = {"perfil_instagram", "metricas_dos_posts", "consultar_historico"}
MAX_CONSULTAS = 4
POSTS_LIDOS = 30
MINIMO_POR_FORMATO = 5  # abaixo disso é cedo pra concluir (regra da skill)
CAMPOS = ("alcance", "visualizacoes", "curtidas", "comentarios", "salvamentos", "compartilhamentos")

SISTEMA_BUSCA = """Tu és o Analista de marketing de uma pequena empresa. Vais fazer o relatório da semana do Instagram dela.
Usa as ferramentas pra buscar o que precisa: o perfil, as métricas dos posts (até 30) e o histórico dos planos.
Não repete consulta. Quando tiver o suficiente, para de chamar ferramentas e responde só: pronto."""

SISTEMA_RELATORIO = """Tu és o Analista de marketing de uma pequena empresa e escreve o relatório da semana do Instagram
dela pro dono ler.

Regras:
- Usa só os números que vieram. As contas já estão feitas: não soma, não calcula e não arredonda.
- Campo vazio (null) é número que faltou: diz que faltou.
- A semana é o período informado. Se não teve post na semana, diz isso no resumo e analisa os posts anteriores. Semana
  sem post não é número que faltou.
- O resumo e as explicações do melhor e do pior citam pelo menos um número cada.
- Compara só com os outros posts da própria conta. Não afirma causa.
- Formato com menos de 5 posts: diz que é cedo pra concluir.
- O melhor e o pior post já vêm escolhidos. Explica cada um com os números dele. No texto, cita o post pelo assunto
  da legenda, nunca pelo número da lista.
- Exatamente três recomendações, que o Diretor consiga aplicar no próximo plano (formato, tema ou horário).
- Número decimal com vírgula e porcentagem com %. Data como 25/11. Nunca escreve null.
- Português do Brasil, com todos os acentos, simples, frases curtas."""


def _dia(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}"


def _numero(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def preparar(posts: list[dict], inicio: str, fim: str, agora: datetime | None = None) -> dict:
    """Numera os posts e faz as contas: taxa por post, totais da semana e médias por formato."""
    agora = agora or datetime.now()
    saida = []
    for p in sorted(posts, key=lambda p: p.get("publicado_em") or "", reverse=True):
        m = p.get("metricas") or {}
        item = {k: p.get(k) for k in ("publicado_em", "formato", "legenda", "link")}
        item |= {k: _numero(m.get(k)) for k in CAMPOS}
        partes = [item[k] for k in ("curtidas", "comentarios", "salvamentos", "compartilhamentos")]
        item["taxa_engajamento"] = (round(100 * sum(partes) / item["alcance"], 1)
                                    if item["alcance"] and None not in partes else None)
        if _numero(m.get("tempo_medio_s")) is not None:
            item["tempo_medio_s"] = m["tempo_medio_s"]
        quando = p.get("publicado_em") or ""
        item["na_semana"] = inicio <= quando[:10] <= fim
        item["parcial"] = bool(quando) and agora - datetime.fromisoformat(quando) < timedelta(days=2)
        item["n"] = len(saida) + 1
        saida.append(item)

    def _media(itens: list[dict], campo: str):
        vals = [i[campo] for i in itens if i[campo] is not None]
        media = round(sum(vals) / len(vals), 1) if vals else None
        return int(media) if media is not None and float(media).is_integer() else media

    formatos = {}
    for f in dict.fromkeys(i["formato"] for i in saida):
        do_formato = [i for i in saida if i["formato"] == f]
        formatos[f] = {"posts": len(do_formato), "cedo_pra_concluir": len(do_formato) < MINIMO_POR_FORMATO,
                       **{f"media_{c}": _media(do_formato, c) for c in (*CAMPOS, "taxa_engajamento")}}
    semana = [i for i in saida if i["na_semana"]]
    totais = {c: sum(v) if (v := [i[c] for i in semana if i[c] is not None]) else None for c in CAMPOS}
    # Melhor e pior pela taxa de engajamento: da semana, se ela tem pelo menos dois posts com número fechado; se não, de
    # todos os posts lidos.
    fechados = [i for i in saida if i["taxa_engajamento"] is not None and not i["parcial"]]
    base = [i for i in fechados if i["na_semana"]]
    base = sorted(base if len(base) > 1 else fechados, key=lambda i: i["taxa_engajamento"])
    melhor, pior = (base[-1]["n"], base[0]["n"]) if len(base) > 1 else (0, 0)
    return {"inicio": inicio, "fim": fim, "posts": saida, "por_formato": formatos, "melhor": melhor, "pior": pior,
            "semana": {"posts": len(semana), **totais, "taxa_engajamento_media": _media(semana, "taxa_engajamento")}}


def _pedido(d: dict, dados: dict, extras: dict) -> str:
    posts = {p["n"]: p for p in dados["posts"]}
    semana = (json.dumps(dados["semana"], ensure_ascii=False) if dados["semana"]["posts"]
              else "Nenhum post publicado na semana (não é número que faltou).")
    escolha = "\n".join(f"{rot}: {json.dumps(posts[n], ensure_ascii=False)}" for rot, n in
                        (("Melhor post", dados["melhor"]), ("Pior post", dados["pior"])) if n)
    return "\n\n".join([
        f"Marca: {d['nome']} ({d.get('segmento', '')}). Assuntos do perfil: {', '.join(d.get('pilares') or [])}.",
        f"Semana analisada (copia igual): {_dia(dados['inicio'])} a {_dia(dados['fim'])}.",
        "Restrições da marca (valem pras recomendações):\n" + json.dumps(d.get("restricoes") or [], ensure_ascii=False),
        "Totais da semana:\n" + semana,
        escolha or "Não há posts suficientes pra dizer o melhor e o pior: deixa as explicações vazias.",
        "Médias por formato (todos os posts lidos):\n" + json.dumps(dados["por_formato"], ensure_ascii=False),
        "Posts, do mais novo pro mais antigo:\n" + json.dumps(dados["posts"], ensure_ascii=False),
        "Outras consultas:\n" + json.dumps(extras, ensure_ascii=False),
    ])


async def _chamar(sessao: ClientSession, nome: str, args: dict, marca_id: str):
    """Executa a ferramenta no servidor MCP. O negócio é sempre o aberto, nunca o que o modelo escreveu."""
    args = {**args, "marca_id": marca_id}
    if nome == "metricas_dos_posts":
        args["quantidade"] = POSTS_LIDOS
    texto = _texto(await sessao.call_tool(nome, args))
    try:
        return texto, json.loads(texto)
    except ValueError:
        return texto, {"erro": texto[:200]}


async def _coletar(sessao: ClientSession, d: dict, chamadas: list) -> tuple[dict, int]:
    """O modelo escolhe as consultas. Se ele não pedir as métricas, o código pede, porque sem elas não há relatório."""
    coletado, consultas = {}, 0
    if not config.MODO_TESTE:
        ferramentas = [f for f in (await sessao.list_tools()).tools if f.name in FERRAMENTAS]
        decls = [types.FunctionDeclaration(name=f.name, description=f.description,
                                           parameters_json_schema=f.input_schema) for f in ferramentas]
        contents = [types.Content(role="user", parts=[types.Part(
            text=f"Marca: {d['nome']}. Id da marca: {d['id']}. Hoje é {date.today().isoformat()}.")])]
        while consultas < MAX_CONSULTAS:
            r, ch = await llm.responder_async(contents, SISTEMA_BUSCA, tools=[types.Tool(function_declarations=decls)])
            chamadas.append(ch)
            pedidos = (r.function_calls or [])[: MAX_CONSULTAS - consultas]
            if not pedidos:
                break
            contents.append(r.candidates[0].content)
            respostas = []
            for fc in pedidos:
                if fc.name in FERRAMENTAS:
                    texto, dado = await _chamar(sessao, fc.name, dict(fc.args or {}), d["id"])
                    coletado[fc.name] = dado
                else:
                    texto = "ferramenta não permitida"
                respostas.append(types.Part.from_function_response(name=fc.name, response={"resultado": texto}))
                consultas += 1
            contents.append(types.Content(role="user", parts=respostas))
    if "metricas_dos_posts" not in coletado:
        coletado["metricas_dos_posts"] = (await _chamar(sessao, "metricas_dos_posts", {}, d["id"]))[1]
        consultas += 1
    return coletado, consultas


def _relatorio_de_teste() -> RelatorioSemanal:
    return RelatorioSemanal(
        resumo="Relatório do modo de teste: os números são reais, a leitura não usa o Gemini.",
        por_que_melhor="Maior taxa de engajamento pelo alcance.", por_que_pior="Menor taxa de engajamento pelo alcance.",
        limites="(modo de teste)", recomendacoes=["(modo de teste) 1", "(modo de teste) 2", "(modo de teste) 3"])


async def _buscar(d: dict) -> tuple[dict, list, int]:
    chamadas: list = []
    async with stdio_client(_servidor()) as (leitura, escrita):
        async with ClientSession(leitura, escrita) as sessao:
            await sessao.initialize()
            coletado, consultas = await _coletar(sessao, d, chamadas)
    return coletado, chamadas, consultas


def analisar(diretrizes: dict):
    """Relatório dos últimos 7 dias, até hoje. Devolve (RelatorioSemanal, dados, Chamada somada, consultas)."""
    fim = date.today()
    inicio = (fim - timedelta(days=6)).isoformat()
    fabrica = asyncio.ProactorEventLoop if sys.platform == "win32" else None  # subprocesso no Windows
    try:
        coletado, chamadas, consultas = asyncio.run(_buscar(diretrizes), loop_factory=fabrica)
    except BaseExceptionGroup as g:  # o cliente do MCP embrulha o erro; o dono vê a mensagem de dentro
        e: BaseException = g
        while isinstance(e, BaseExceptionGroup):
            e = e.exceptions[0]
        raise RuntimeError(str(e)) from g
    posts = coletado.pop("metricas_dos_posts")
    if not isinstance(posts, list):
        raise RuntimeError("Não consegui ler as métricas do Instagram. " + str((posts or {}).get("erro", "")))
    if not posts:
        raise RuntimeError("O perfil ainda não tem post com métricas pra analisar.")
    dados = preparar(posts, inicio, fim.isoformat())
    if config.MODO_TESTE:
        return _relatorio_de_teste(), dados, llm.Chamada("modo de teste", None, 0.0), consultas
    rel, ch = llm.gerar(skills.com_skill(SISTEMA_RELATORIO, "analista"), _pedido(diretrizes, dados, coletado),
                        RelatorioSemanal, 0.3)
    chamadas.append(ch)
    rel.recomendacoes = rel.recomendacoes[:3]
    tokens = sum(c.tokens or 0 for c in chamadas) or None
    return rel, dados, llm.Chamada(ch.modelo, tokens, round(sum(c.duracao_s for c in chamadas), 1)), consultas
