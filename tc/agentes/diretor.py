"""Agente Diretor de Marketing: monta o plano de posts e stories do Instagram pra um período de 1 a 4 semanas.

Usa as diretrizes da marca, o pedido do dono (o que pesquisar e as ideias dele) e o resultado da Pesquisa.
Ele decide quantos posts e stories entram por semana e explica a escolha na justificativa.
"""

import json
from datetime import date, timedelta

from .. import config, llm, skills
from ..modelos import ConteudoPlanejado, PlanoDeConteudo

NOME = "Diretor de Marketing"
DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]

SISTEMA = """Tu és o Diretor de Marketing de uma pequena empresa e planeja o Instagram dela.
Monta o plano de posts e stories do período pedido, seguindo as diretrizes da marca.

Quantidade:
- Tu decide quantos posts e stories entram por semana: entre 2 e 5 posts e entre 3 e 7 stories, pensando no que o dono
  de uma pequena empresa consegue aprovar e no que a marca tem pra mostrar. Se as diretrizes trazem uma frequência,
  segue ela. Na justificativa, explica por que essa frequência sem escrever os números (o app mostra a contagem).
- Cada conteúdo cai numa das datas do período. No máximo um post por dia. Story pode cair no mesmo dia de um post, em outro horário.

Conteúdo:
- Usa todas as ideias do dono. Se alguma fere uma restrição da marca, deixa de fora e diz na justificativa.
- Usa as tendências da pesquisa que combinam com a marca. Alerta de notícia vira conteúdo o quanto antes no período.
- Post: "imagem única", "carrossel" ou "reels", escolhido pela skill abaixo. Reels só quando a ideia diz o que
  filmar ou quais fotos reais do negócio usar.
  Story: formato "story", imagem vertical com texto curto. Story publicado pela API não tem enquete nem link,
  então a chamada do story é responder no direct, ver o post ou passar na loja.
- Distribui entre os pilares e varia o objetivo. Não repete tema do histórico.
- Origem de cada conteúdo: "ideia do dono", "tendência", "notícia" ou "diretrizes".
- Respeita todas as restrições. Nada de preço, promoção ou promessa que não esteja nas diretrizes.
- Português do Brasil, simples. A ideia de cada conteúdo cabe em uma ou duas frases.
- Se vier o relatório do Analista, aplica as recomendações que combinam com a marca e diz na justificativa qual usou,
  sem escrever números. Ele vale menos que as ideias do dono e as restrições.
- Se vier um pedido de ajuste, muda só o que foi pedido e mantém o resto do plano anterior igual."""


def datas_do_periodo(inicio: str, semanas: int) -> list[date]:
    d0 = date.fromisoformat(inicio)
    return [d0 + timedelta(days=i) for i in range(7 * semanas)]


def _pedido(diretrizes, inicio, semanas, pedido_dono, pesquisa, historico, anterior, ajuste, descartado,
            relatorio=None) -> str:
    datas = datas_do_periodo(inicio, semanas)
    partes = [
        f"Período: {semanas} semana(s), de {datas[0].isoformat()} a {datas[-1].isoformat()}.",
        "Datas do período: " + ", ".join(f"{d.isoformat()} ({DIAS[d.weekday()]})" for d in datas),
        "Diretrizes da marca:\n" + json.dumps({k: v for k, v in diretrizes.items() if k != "logo"},
                                              ensure_ascii=False, indent=2),
        f"O dono quer pesquisar: {pedido_dono.get('termos') or 'nada em especial'}",
        f"Ideias do dono: {pedido_dono.get('ideias') or 'nenhuma'}",
        "Resultado da pesquisa:\n" + (json.dumps(pesquisa, ensure_ascii=False, indent=2) if pesquisa else "sem pesquisa"),
        "Histórico (já publicado ou aprovado):\n" + (json.dumps(historico, ensure_ascii=False) if historico else "nenhum"),
    ]
    if relatorio:
        partes.append("Relatório do Analista, o mais recente:\n" + json.dumps(relatorio, ensure_ascii=False))
    if anterior and ajuste:
        partes.append("Plano anterior:\n" + json.dumps(anterior, ensure_ascii=False, indent=2))
        partes.append(f"Pedido de ajuste do dono: {ajuste}")
    elif descartado:
        partes.append("O dono descartou este plano e pediu outro do zero, com temas e ideias diferentes:\n"
                      + json.dumps(descartado, ensure_ascii=False, indent=2))
    return "\n\n".join(partes)


def _organizar(plano: PlanoDeConteudo, inicio: str, semanas: int) -> PlanoDeConteudo:
    """Tira o que caiu fora do período e ordena por data e horário. O dia da semana sai da data, no código."""
    validas = {d.isoformat() for d in datas_do_periodo(inicio, semanas)}
    plano.conteudos = sorted((c for c in plano.conteudos if c.data in validas), key=lambda c: (c.data, c.horario))
    return plano


def _plano_de_teste(diretrizes, inicio, semanas, pedido_dono, pesquisa, ajuste, versao) -> PlanoDeConteudo:
    """Resposta pronta do modo de teste, sem chamar o Gemini: 3 posts e 4 stories por semana."""
    pilares = diretrizes.get("pilares") or ["conteúdo da marca"]
    horarios = diretrizes.get("horarios_preferidos") or ["12:00"]
    chamadas = diretrizes.get("chamadas") or ["seguir o perfil"]
    ideias = [i.strip() for i in (pedido_dono.get("ideias") or "").replace("\n", ";").split(";") if i.strip()]
    alertas = (pesquisa or {}).get("alertas") or []
    conteudos, n = [], 0
    for s in range(semanas):
        d0 = date.fromisoformat(inicio) + timedelta(days=7 * s)
        for dia, tipo in ((0, "post"), (1, "story"), (2, "post"), (3, "story"), (4, "post"), (5, "story"), (6, "story")):
            pilar = pilares[(n + versao - 1) % len(pilares)]
            origem, tema = "diretrizes", f"{pilar.capitalize()} (teste {versao}.{n + 1})"
            if n == 0 and alertas:
                origem, tema, tipo = "notícia", alertas[0]["titulo"][:80], "story"
            elif ideias and n % 3 == 1:
                origem, tema = "ideia do dono", ideias[(n // 3) % len(ideias)]
            conteudos.append(ConteudoPlanejado(
                data=(d0 + timedelta(days=dia)).isoformat(), horario=horarios[n % len(horarios)], tipo=tipo,
                formato="story" if tipo == "story" else ("carrossel" if dia == 2 else "imagem única"), pilar=pilar,
                objetivo=["alcance", "engajamento", "conversão", "relacionamento"][n % 4], origem=origem, tema=tema,
                ideia="Conteúdo de exemplo do modo de teste.", chamada=chamadas[n % len(chamadas)]))
            n += 1
    just = "Plano de teste, montado sem o Gemini pra conferir o fluxo: 3 posts e 4 stories por semana."
    if ajuste:
        just += f" Ajuste pedido: {ajuste}"
    return PlanoDeConteudo(foco=f"Plano de teste, versão {versao}", conteudos=conteudos, justificativa=just)


def planejar(diretrizes: dict, inicio: str, semanas: int, pedido_dono: dict, pesquisa: dict | None,
             historico: list, versao: int, anterior: dict | None = None, ajuste: str | None = None,
             descartado: dict | None = None, relatorio: dict | None = None):
    """Devolve (PlanoDeConteudo, llm.Chamada). `anterior` + `ajuste` = pedido de ajuste; `descartado` = refazer do
    zero sem repetir aquele plano."""
    if config.MODO_TESTE:
        plano = _plano_de_teste(diretrizes, inicio, semanas, pedido_dono, pesquisa, ajuste, versao)
        return _organizar(plano, inicio, semanas), llm.Chamada("modo de teste", None, 0.0)
    pedido = _pedido(diretrizes, inicio, semanas, pedido_dono, pesquisa, historico, anterior, ajuste, descartado, relatorio)
    plano, chamada = llm.gerar(skills.com_skill(SISTEMA, "diretor"), pedido, PlanoDeConteudo)
    return _organizar(plano, inicio, semanas), chamada
