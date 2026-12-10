"""Agente de Pesquisa: descobre o que está em alta pro negócio e quais notícias ele precisa comentar.

É o primeiro agente que decide o que consultar, por isso usa o servidor MCP (decisão de 12/11): ele recebe a lista
de ferramentas do servidor, escolhe as buscas (termo, fonte, período) e o código executa cada chamada no servidor.
Depois, uma segunda etapa sem ferramentas transforma os resultados em tendências e alertas (saída estruturada).

No modo de teste não há Gemini pra escolher as buscas: o código chama as ferramentas pelo MCP com os termos do dono
e monta um resultado simples. Assim o servidor MCP e as fontes são testados mesmo sem chave.
"""

import asyncio
import json
import os
import sys

from google.genai import types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .. import config, llm, skills
from ..modelos import Alerta, ResultadoPesquisa, Tendencia

NOME = "Pesquisa"
FERRAMENTAS = {"buscar_videos_populares", "buscar_noticias", "pesquisas_relacionadas", "consultar_historico"}
MAX_CONSULTAS = 8  # teto de chamadas de ferramenta por pesquisa, pra limitar tempo e custo

SISTEMA_BUSCA = """Tu és o agente de Pesquisa de marketing de uma pequena empresa.
Usa as ferramentas pra descobrir o que está em alta sobre os assuntos que o dono pediu e sobre o segmento da marca:
vídeos populares, o que as pessoas buscam e notícias recentes.

Regras:
- No máximo 8 consultas no total. Termos curtos, de 2 a 4 palavras, em português.
- Cobre os assuntos do dono primeiro. Pra notícia local, junta o termo com a cidade da marca.
- Consulta o histórico da marca uma vez, pra saber o que ela já postou.
- Quando tiver o suficiente, para de chamar ferramentas e responde só: pronto."""

SISTEMA_SINTESE = """Tu és o agente de Pesquisa de marketing de uma pequena empresa.
Recebe os resultados das buscas e devolve o que interessa pra planejar o Instagram da marca.

Regras:
- Usa só o que está nos resultados. Não inventa vídeo, número nem notícia.
- Tendências: até 6, as mais úteis pra marca, sem repetir o que já está no histórico.
- Alertas: só notícia que afeta o negócio ou o público dele e merece um post ou story nos próximos dias
  (mudança de lei ou de regra, evento na cidade, data comemorativa do setor, problema que o cliente vai sentir).
  Notícia que só cita o segmento não vira alerta. Se nenhuma servir, a lista fica vazia.
- O link do alerta é copiado do resultado, sem mudar nada.
- Português do Brasil, frases curtas."""


def _servidor() -> StdioServerParameters:
    return StdioServerParameters(command=sys.executable, args=["-m", "tc.mcp_servidor"],
                                 cwd=str(config.RAIZ), env=dict(os.environ))


def _texto(resultado) -> str:
    return resultado.content[0].text if resultado.content else "{}"


def _registrar_bruto(brutos: dict, ferramenta: str, args: dict, texto: str) -> None:
    try:
        dado = json.loads(texto)
    except ValueError:
        dado = {"erro": texto[:200]}
    brutos.setdefault(ferramenta, []).append({"args": args, "resultado": dado})


def _compacto(brutos: dict) -> str:
    """Resultados enxutos pra síntese: só os campos que o agente precisa ler."""
    linhas = []
    for ferramenta, chamadas in brutos.items():
        for c in chamadas:
            res = c["resultado"]
            if isinstance(res, list) and res and isinstance(res[0], dict):
                campos = ("titulo", "canal", "fonte", "data", "publicado", "visualizacoes", "curto", "link", "tema", "tipo")
                res = [{k: v for k, v in item.items() if k in campos} for item in res]
            linhas.append(f"{ferramenta}({json.dumps(c['args'], ensure_ascii=False)}): {json.dumps(res, ensure_ascii=False)}")
    return "\n".join(linhas)


def _pedido_busca(diretrizes: dict, termos: list[str]) -> str:
    return (f"Marca: {diretrizes['nome']} ({diretrizes.get('segmento', '')}, {diretrizes.get('cidade', '')}). "
            f"Id da marca pro histórico: {diretrizes['id']}.\n"
            f"Assuntos que o dono quer pesquisar: {', '.join(termos)}.")


async def _com_gemini(sessao: ClientSession, diretrizes: dict, termos: list[str], brutos: dict) -> tuple:
    # As ferramentas do Instagram (perfil e métricas) são do Analista; a Pesquisa usa só as de pesquisa.
    ferramentas = [f for f in (await sessao.list_tools()).tools if f.name in FERRAMENTAS]
    decls = [types.FunctionDeclaration(name=f.name, description=f.description,
                                       parameters_json_schema=f.input_schema) for f in ferramentas]
    contents = [types.Content(role="user", parts=[types.Part(text=_pedido_busca(diretrizes, termos))])]
    chamadas, consultas = [], 0
    while consultas < MAX_CONSULTAS:
        r, ch = await llm.responder_async(contents, skills.com_skill(SISTEMA_BUSCA, "pesquisa"), tools=[types.Tool(function_declarations=decls)])
        chamadas.append(ch)
        pedidos = (r.function_calls or [])[: MAX_CONSULTAS - consultas]
        if not pedidos:
            break
        contents.append(r.candidates[0].content)
        respostas = []
        for fc in pedidos:
            args = dict(fc.args or {})
            texto = _texto(await sessao.call_tool(fc.name, args))
            _registrar_bruto(brutos, fc.name, args, texto)
            respostas.append(types.Part.from_function_response(name=fc.name, response={"resultado": texto}))
            consultas += 1
        contents.append(types.Content(role="user", parts=respostas))
    pedido = (_pedido_busca(diretrizes, termos) + "\n\nResultados das buscas:\n" + _compacto(brutos))
    resultado, ch = await asyncio.to_thread(llm.gerar, skills.com_skill(SISTEMA_SINTESE, "pesquisa"), pedido, ResultadoPesquisa, 0.3)
    chamadas.append(ch)
    return resultado, chamadas, consultas


async def _modo_teste(sessao: ClientSession, diretrizes: dict, termos: list[str], brutos: dict) -> tuple:
    consultas = 0
    for termo in termos[:2]:
        for ferramenta, args in (("buscar_videos_populares", {"termo": termo}), ("pesquisas_relacionadas", {"termo": termo}),
                                 ("buscar_noticias", {"termo": f"{termo} {diretrizes.get('cidade', '').split(',')[0]}".strip()})):
            _registrar_bruto(brutos, ferramenta, args, _texto(await sessao.call_tool(ferramenta, args)))
            consultas += 1
    relacionadas = [s for c in brutos.get("pesquisas_relacionadas", []) if isinstance(c["resultado"], list) for s in c["resultado"]]
    noticias = [n for c in brutos.get("buscar_noticias", []) if isinstance(c["resultado"], list) for n in c["resultado"]]
    resultado = ResultadoPesquisa(
        resumo="Pesquisa do modo de teste: as buscas são reais (menos os vídeos, sem chave do YouTube), "
               "mas a leitura dos resultados é automática, sem o Gemini.",
        tendencias=[Tendencia(tema=s, por_que="Aparece nas pesquisas relacionadas.", como_usar="(modo de teste)")
                    for s in relacionadas[:4]],
        alertas=[Alerta(titulo=n["titulo"], link=n["link"], urgencia="média", por_que_comentar="(modo de teste) conferir se vale comentar",
                        sugestao="(modo de teste)") for n in noticias[:1]],
    )
    return resultado, [llm.Chamada("modo de teste", None, 0.0)], consultas


async def _pesquisar(diretrizes: dict, termos: list[str]) -> tuple:
    brutos: dict = {}
    async with stdio_client(_servidor()) as (leitura, escrita):
        async with ClientSession(leitura, escrita) as sessao:
            await sessao.initialize()
            fazer = _modo_teste if config.MODO_TESTE else _com_gemini
            resultado, chamadas, consultas = await fazer(sessao, diretrizes, termos, brutos)
    return resultado, brutos, chamadas, consultas


def pesquisar(diretrizes: dict, termos: list[str]):
    """Devolve (ResultadoPesquisa, brutos por ferramenta, Chamada somada, número de consultas)."""
    termos = [t for t in termos if t] or diretrizes.get("termos_pesquisa") or [diretrizes.get("segmento", "")]
    fabrica = asyncio.ProactorEventLoop if sys.platform == "win32" else None  # subprocesso no Windows
    resultado, brutos, chamadas, consultas = asyncio.run(_pesquisar(diretrizes, termos), loop_factory=fabrica)
    tokens = sum(c.tokens or 0 for c in chamadas) or None
    total = llm.Chamada(chamadas[-1].modelo, tokens, round(sum(c.duracao_s for c in chamadas), 1))
    return resultado, brutos, total, consultas
