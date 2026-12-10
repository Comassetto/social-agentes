"""Interface do Social Agentes (FastAPI), pensada pro dono da empresa. Telas: Planejar, plano (com a produção), conteúdo,
Tendências, Referências, Meu negócio e Instagram.

HTML montado no servidor, sem build. Estilo em static/app.css e o pouco de JavaScript em static/app.js.
"""

import json
import re
import secrets
import threading
import time
import unicodedata
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from html import escape as _e
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import artes, banco, buffer, config, instagram, publicador
from .agentes import analista, diretor, pesquisa
from .fluxos import planejamento, producao
from .icones import icone

APP = "Social Agentes"
VERSAO_ESTATICOS = "9"
ARQUIVOS = config.DADOS / "arquivos"  # logos e, depois, referências: dados/arquivos/<marca>/

banco.iniciar()


@asynccontextmanager
async def _vida(_app):
    producao.iniciar_trabalhador()  # fila da produção (Copywriter, Designer e Revisor)
    publicador.iniciar()  # agendador: publica na hora marcada e renova o token do Instagram
    yield


app = FastAPI(title=APP, lifespan=_vida)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
ARQUIVOS.mkdir(parents=True, exist_ok=True)
app.mount("/arquivos", StaticFiles(directory=ARQUIVOS), name="arquivos")

NAV = [("planejar", "Planejar", "/", "calendario"), ("tendencias", "Tendências", "/tendencias", "tendencia"),
       ("referencias", "Referências", "/referencias", "imagem"), ("negocio", "Meu negócio", "/negocio", "loja")]
PERIODOS = {1: ("1 semana", "7 dias"), 2: ("2 semanas", "14 dias"), 4: ("1 mês", "4 semanas")}
DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
ESPERA_PLANO = "Pesquisando vídeos, buscas e notícias…|O Diretor está montando o plano…|Organizando os posts e stories…"


# ---------- utilidades ----------

def _dia_mes(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {MESES[d.month - 1]}"


def _intervalo(inicio: str, semanas: int) -> str:
    fim = (date.fromisoformat(inicio) + timedelta(days=7 * semanas - 1)).isoformat()
    return f"{_dia_mes(inicio)} a {_dia_mes(fim)}"


def _proxima_segunda() -> str:
    hoje = date.today()
    return (hoje + timedelta(days=(7 - hoje.weekday()) % 7 or 7)).isoformat()


def _quando(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    dia = "hoje" if d.date() == date.today() else _dia_mes(iso)
    return f"{dia} às {d:%H:%M}"


def _visualizacoes(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} mi".replace(".", ",")
    return f"{n / 1_000:.0f} mil" if n >= 1_000 else str(n)


def _luminancia(hexa: str) -> float:
    r, g, b = (int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _negocio() -> dict:
    """O negócio aberto no app (o escolhido em Meu negócio)."""
    m = banco.marca_atual()
    if not m:
        return {"id": "", "nome": "Sem negócio", "segmento": "", "iniciais": "?", "cor": "#4338ca", "termos": [],
                "logo": "", "instagram": "", "d": {}}
    d = m["diretrizes"]
    nome = re.sub(r"\s*\(.*?\)", "", d["nome"]).strip()
    palavras = [p for p in nome.split() if p[0].isalpha() and p.lower() not in {"de", "da", "do", "e"}]
    achada = next((m.group(0) for c in d.get("cores", []) if (m := re.search(r"#[0-9a-fA-F]{6}", c))), "#4338ca")
    cor = achada if (1.05 / (_luminancia(achada) + 0.05)) >= 4.5 else "#4338ca"  # texto branco legível
    logo = f'/arquivos/{d["id"]}/{d["logo"]}' if d.get("logo") else ""
    return {"id": d["id"], "nome": d["nome"], "segmento": d.get("segmento", ""), "cor": cor, "logo": logo,
            "iniciais": "".join(p[0] for p in palavras[-2:]).upper() or "?", "termos": d.get("termos_pesquisa", []),
            "instagram": d.get("instagram", ""), "d": d}


def _avatar(n: dict, classe: str = "avatar") -> str:
    if n["logo"]:
        return f'<span class="{classe} com-logo"><img src="{_e(n["logo"])}" alt="Logo de {_e(n["nome"])}"></span>'
    return f'<span class="{classe}" style="background:{n["cor"]}">{_e(n["iniciais"])}</span>'


def _chip(texto: str, classe: str, ic: str | None = None) -> str:
    return f'<span class="chip {classe}">{icone(ic) if ic else ""}{_e(texto)}</span>'


def _status(s: str) -> str:
    return _chip(s.capitalize(), "s-" + s.replace(" ", "-"))


# ---------- casca ----------

def _alerta_do_topo() -> str:
    limite = (datetime.now() - timedelta(days=3)).isoformat()
    alertas = []
    n = _negocio()
    p = banco.ultima_pesquisa(n["id"]) if n["id"] else None
    if p and p["criado_em"] >= limite:
        alertas += p["resultado"]["alertas"]
    if not alertas:
        return ""
    mais = f" e mais {len(alertas) - 1}" if len(alertas) > 1 else ""
    return (f'<div class="faixa-alerta">{icone("alerta")}<p><b>Notícia pra comentar:</b> {_e(alertas[0]["titulo"])}{mais}</p>'
            f'<a href="/tendencias#alertas">Ver</a></div>')


def _pagina(titulo: str, aba: str, corpo: str, rodape: str = "", alerta: bool = True,
            atualizar: bool = False) -> HTMLResponse:
    n = _negocio()
    nav = "".join(f'<a href="{href}" class="nav-item{" ativo" if aba == chave else ""}">{icone(ic)}<span>{rot}</span></a>'
                  for chave, rot, href, ic in NAV)
    avatar = _avatar(n)
    teste = ('<span class="chip-teste" title="As buscas de notícia e de pesquisas relacionadas são reais, mas os agentes '
             'não usam o Gemini e os vídeos são exemplos. Põe as chaves no .env pra usar de verdade.">Modo de teste</span>'
             if config.MODO_TESTE else "")
    marca_app = f'<div class="marca-app">{icone("logo")}<span>{APP}</span></div>'
    return HTMLResponse(f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>{_e(titulo)} · {APP}</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/static/app.css?v={VERSAO_ESTATICOS}"></head>
<body class="{"tem-barra" if rodape else ""}"{' data-atualizar="8"' if atualizar else ""}>
<aside class="lateral">{marca_app}<nav>{nav}</nav>
<a class="negocio" href="/negocio">{avatar}<div><b>{_e(n["nome"])}</b><small>{_e(n["segmento"])}</small></div></a></aside>
<div class="conteudo"><header class="topo">{marca_app}<div style="display:flex;gap:10px;align-items:center">{teste}</div></header>
<main>{_alerta_do_topo() if alerta else ""}{corpo}</main></div>
<nav class="barra-baixo">{nav}</nav>{rodape}
<div class="carregando" id="carregando" hidden><div class="carregando-cartao"><div class="giro"></div><p id="carregando-msg"></p>
<p class="meta" style="font-weight:500;margin-top:6px">Os agentes estão trabalhando. Não fecha esta página.</p></div></div>
<script src="/static/app.js?v={VERSAO_ESTATICOS}"></script></body></html>""")


def _erro(aba: str, msg: str, voltar: str) -> HTMLResponse:
    return _pagina("Erro", aba, f'<div class="cabecalho"><div><h1>Algo deu errado</h1><p>{_e(msg)}</p></div></div>'
                                f'<a class="botao" href="{voltar}">{icone("voltar")} Voltar</a>', alerta=False)


# ---------- Planejar ----------

def _contagem(conteudos: list) -> tuple[int, int]:
    posts = sum(c["tipo"] == "post" for c in conteudos)
    return posts, len(conteudos) - posts


@app.get("/", response_class=HTMLResponse)
def inicio():
    n = _negocio()
    sugestoes = "".join(f'<button type="button" class="chip-sugestao" data-campo="termos" data-termo="{_e(t)}">{_e(t)}</button>'
                        for t in n["termos"])
    periodos = "".join(f'<label class="periodo"><input type="radio" name="semanas" value="{k}" {"checked" if k == 1 else ""}>'
                       f'<span><b>{rot}</b><small>{sub}</small></span></label>' for k, (rot, sub) in PERIODOS.items())
    # um cartão por planejamento (a versão mais nova)
    vistos, cartoes = set(), []
    for p in banco.planos(n["id"]) if n["id"] else []:
        if p["thread_id"] in vistos:
            continue
        vistos.add(p["thread_id"])
        posts, stories = _contagem(p["conteudo"]["conteudos"])
        cartoes.append(f'<a class="plano-cartao" href="/planos/{p["id"]}"><div class="plano-topo"><b>{_intervalo(p["inicio"], p["semanas"])}</b>'
                       f'{_status(p["status"])}</div><div class="plano-meta"><span>{icone("post")}{posts} posts</span>'
                       f'<span>{icone("story")}{stories} stories</span><span>versão {p["versao"]}</span></div></a>')
    lista = "".join(cartoes) or '<div class="vazio">Teu primeiro plano vai aparecer aqui.</div>'
    faltam = [rot for chave, rot in ESSENCIAIS if not _preenchido(n["d"].get(chave))]
    faixa = (f'<a class="faixa-cadastro" href="/negocio/editar">{icone("loja")}<p><b>Completa o cadastro do teu negócio.</b> '
             f'Falta: {_e(", ".join(faltam))}. Com isso os agentes acertam o assunto e o jeito de falar.</p>'
             f'<span>Completar</span></a>' if faltam and n["id"] else "")
    corpo = f"""{faixa}<div class="cabecalho"><div><h1>Planejar conteúdo</h1>
<p>Conta o que tu quer pesquisar e as ideias que já tem. Os agentes pesquisam o que está em alta e montam teus posts e stories.</p></div></div>
<div class="duas-colunas">
<form class="cartao" method="post" action="/planos" data-carregando="{ESPERA_PLANO}">
  <input type="hidden" name="marca_id" value="{_e(n["id"])}">
  <div class="campo"><label for="termos">{icone("lupa")}O que pesquisar <span class="opcional">opcional</span></label>
    <input type="text" id="termos" name="termos" placeholder="Ex.: pão caseiro, bolo de aniversário" autocomplete="off">
    <div class="sugestoes">{"Sugestões:" if sugestoes else ""}{sugestoes}</div></div>
  <div class="campo"><label for="ideias">{icone("ideia")}Ideias que tu já tem <span class="opcional">opcional</span></label>
    <textarea id="ideias" name="ideias" rows="3" placeholder="Ex.: mostrar o forno às 5h da manhã; a história da receita do pão de milho"></textarea>
    <p class="ajuda">Separa uma ideia da outra com ponto e vírgula.</p></div>
  <div class="campo"><span class="rotulo">{icone("calendario")}Período <span class="opcional">começa em {_dia_mes(_proxima_segunda())}</span></span>
    <div class="periodos">{periodos}</div></div>
  <button class="botao principal grande">{icone("brilho")}Pesquisar e montar o plano</button>
</form>
<section><h2>Teus planos</h2><div class="lista-planos">{lista}</div></section>
</div>"""
    return _pagina("Planejar", "planejar", corpo)


@app.post("/planos")
def novo_plano(marca_id: str = Form(...), termos: str = Form(""), ideias: str = Form(""), semanas: int = Form(1)):
    if not banco.marca(marca_id):
        raise HTTPException(404, "negócio não encontrado")
    try:
        pid = planejamento.iniciar(marca_id, _proxima_segunda(), semanas if semanas in PERIODOS else 1, termos, ideias)
    except RuntimeError as e:
        return _erro("planejar", str(e), "/")
    return RedirectResponse(f"/planos/{pid}", status_code=303)


def _cartao_conteudo(c: dict) -> str:
    story, d = c["tipo"] == "story", date.fromisoformat(c["data"])
    tipo = "Story" if story else f'Post · {c["formato"]}'
    origem = c["origem"]
    return f"""<article class="conteudo-cartao tipo-{c["tipo"]}">
<div class="conteudo-topo">{_chip(tipo, "t-" + c["tipo"], "story" if story else "post")}<span class="hora">{icone("relogio")}{DIAS[d.weekday()][:3]}, {_dia_mes(c["data"])} · {_e(c["horario"])}</span></div>
<h4>{_e(c["tema"])}</h4><p>{_e(c["ideia"])}</p>
<div class="conteudo-rodape"><span class="chamada">{icone("seta")}{_e(c["chamada"])}</span>{_chip(origem, "o-" + origem.replace(" ", "-"))}</div>
</article>"""


def _bloco_pesquisa(r: dict) -> str:
    tend = "".join(f'<div class="tendencia-cartao"><h4>{_e(t["tema"])}</h4><p>{_e(t["por_que"])}</p>'
                   f'<p class="meta">{_e(t["como_usar"])}</p></div>' for t in r["tendencias"])
    return (f'<p>{_e(r["resumo"])}</p>' + (f'<div class="grade-tendencias">{tend}</div>' if tend else ""))


@app.get("/planos/{plano_id}", response_class=HTMLResponse)
def ver_plano(plano_id: int, erro: str = "", semana: int = 1):
    p = banco.plano(plano_id)
    if not p:
        raise HTTPException(404, "plano não encontrado")
    c = p["conteudo"]
    itens = c["conteudos"]
    posts, stories = _contagem(itens)

    datas = diretor.datas_do_periodo(p["inicio"], p["semanas"])
    aprovado = p["status"] == "aprovado"
    produzidos = banco.conteudos_do_plano(p["id"]) if aprovado else []
    por_semana: dict[int, list] = {}
    for x in produzidos:
        por_semana.setdefault(x["semana"], []).append(x)
    semana = semana if 1 <= semana <= p["semanas"] else 1
    abas, semanas = [], []
    for s in range(p["semanas"]):
        dias_semana = datas[7 * s: 7 * s + 7]
        da_semana = [i for i in itens if dias_semana[0].isoformat() <= i["data"] <= dias_semana[-1].isoformat()]
        sp, ss = _contagem(da_semana)
        ativa = " ativa" if s + 1 == semana else ""
        abas.append(f'<button type="button" class="aba{ativa}" data-semana="{s + 1}">Semana {s + 1}</button>')
        semanas.append(f'<section class="semana{ativa}" data-semana="{s + 1}"><p class="semana-titulo">{_dia_mes(dias_semana[0].isoformat())} a '
                       f'{_dia_mes(dias_semana[-1].isoformat())} · {sp} posts e {ss} stories</p>'
                       f'{_semana_producao(p, s + 1, por_semana.get(s + 1, []), da_semana) if aprovado and da_semana else _planejados(da_semana)}'
                       f'{"" if da_semana else "<div class=vazio>Nada nessa semana.</div>"}</section>')
    abas_html = f'<div class="abas" role="tablist">{"".join(abas)}</div>' if len(abas) > 1 else '<div style="height:22px"></div>'

    rodape, decisao = "", ""
    if p["status"] == "aguardando" and planejamento.esperando(p["thread_id"]) == p["id"]:
        aviso = '<p class="erro-campo">Escreve o que tu quer mudar.</p>' if erro else ""
        rodape = f"""<form class="barra-aprovacao" method="post" action="/planos/{p["id"]}/decisao" data-carregando="O Diretor está refazendo o plano…|Organizando os posts e stories…">
<div class="painel-ajuste" {"" if erro else "hidden"}>{aviso}<div class="linha">
<textarea name="feedback" rows="2" placeholder="Ex.: menos stories na segunda semana; troca o post de quarta por encomenda de bolo"></textarea>
<button class="botao principal" name="decisao" value="ajustar">Enviar</button></div></div>
<div class="barra-linha"><div class="barra-texto"><b>Esse plano está esperando tua aprovação</b><span>Aprova, pede um ajuste ou pede outro do zero.</span></div>
<div class="barra-botoes"><button type="button" class="botao" data-abrir-ajuste>{icone("lapis")}Pedir ajuste</button>
<button class="botao" name="decisao" value="refazer">{icone("refazer")}Outro do zero</button>
<button class="botao principal" name="decisao" value="aprovar">{icone("check")}Aprovar</button></div></div></form>"""
    else:
        fb = f'<p style="margin:8px 0 0"><b>Teu pedido:</b> {_e(p["feedback"])}</p>' if p.get("feedback") else ""
        decisao = (f'<div class="secao"><h2>Decisão</h2><div class="cartao">{_status(p["status"])} '
                   f'<span class="meta">{_e(_quando(p["decidido_em"])) if p["decidido_em"] else ""}</span>{fb}</div></div>')
    if aprovado:
        rodape = _barra_producao(p, produzidos)

    pesq = banco.pesquisa(p["pesquisa_id"]) if p.get("pesquisa_id") else None
    bloco_pesq = (f'<details class="cartao"><summary>{icone("lupa")}O que a Pesquisa achou</summary>'
                  f'<div class="dentro">{_bloco_pesquisa(pesq["resultado"])}</div></details>' if pesq else "")
    pedido = p["pedido"]
    versoes = "".join((f'<span>Versão {v["versao"]}</span>' if v["id"] == p["id"] else
                       f'<a href="/planos/{v["id"]}">Versão {v["versao"]} · {_e(v["status"])}</a>')
                      for v in banco.planos_da_thread(p["thread_id"]))

    def _ev(ev: dict) -> str:
        extra = [x for x in (ev["modelo"], f'{ev["duracao_s"]:.1f} s'.replace(".", ",") if ev["duracao_s"] else None,
                             f'{ev["tokens"]} tokens' if ev["tokens"] else None) if x]
        det = f' · {_e(ev["detalhe"])}' if ev["detalhe"] else ""
        return (f'<li>{ev["criado_em"][11:16]} · <b>{_e(ev["ator"])}</b> {_e(ev["acao"])}{det}'
                f'{"<br>" + " · ".join(_e(x) for x in extra) if extra else ""}</li>')

    registro = "".join(_ev(ev) for ev in banco.eventos_da_thread(p["thread_id"]))
    corpo = f"""<a class="voltar" href="/">{icone("voltar")}Planejar</a>
<div class="cabecalho"><div><span class="sobretitulo">Plano de conteúdo · versão {p["versao"]}</span>
<h1>{_intervalo(p["inicio"], p["semanas"])}</h1><p>{_e(c["foco"])}</p></div>{_status(p["status"])}</div>
<div class="numeros"><div class="numero">{icone("post")}<div><b>{posts}</b><span>posts</span></div></div>
<div class="numero">{icone("story")}<div><b>{stories}</b><span>stories</span></div></div>
<div class="numero">{icone("calendario")}<div><b>{p["semanas"]}</b><span>{"semana" if p["semanas"] == 1 else "semanas"}</span></div></div></div>
<div class="cartao porque"><h3>Por que esse plano</h3><p>{_e(c["justificativa"])}</p>
<p class="meta">Tu pediu pra pesquisar: {_e(pedido.get("termos") or "os assuntos do negócio")} · Tuas ideias: {_e(pedido.get("ideias") or "nenhuma")}</p></div>
{bloco_pesq}{abas_html}{"".join(semanas)}{decisao}
<div class="secao"><h2>Versões</h2><div class="versoes">{versoes}</div></div>
<div class="secao"><h2>O que os agentes fizeram</h2><div class="cartao"><ul class="linha-tempo">{registro}</ul></div></div>"""
    return _pagina("Plano", "planejar", corpo, rodape=rodape,
                   atualizar=any(x["status"] in EM_ANDAMENTO for x in produzidos))


@app.post("/planos/{plano_id}/decisao")
def decidir(plano_id: int, decisao: str = Form(...), feedback: str = Form("")):
    p = banco.plano(plano_id)
    if not p:
        raise HTTPException(404, "plano não encontrado")
    if planejamento.esperando(p["thread_id"]) != plano_id:
        return RedirectResponse(f"/planos/{plano_id}", status_code=303)  # já decidido (clique duplo, página velha)
    if decisao == "ajustar" and not feedback.strip():
        return RedirectResponse(f"/planos/{plano_id}?erro=1", status_code=303)
    try:
        atual = planejamento.decidir(p["thread_id"], decisao, feedback)
    except (RuntimeError, ValueError) as e:
        return _erro("planejar", str(e), f"/planos/{plano_id}")
    if decisao == "aprovar":
        producao.produzir_semana(atual, 1)  # a produção é semana por semana; a 1 começa na hora
    return RedirectResponse(f"/planos/{atual}", status_code=303)


# ---------- Tendências ----------

def _juntar(brutos: dict, ferramenta: str, chave: str, limite: int, ordem: str) -> list:
    itens = [i for c in brutos.get(ferramenta, []) if isinstance(c["resultado"], list) for i in c["resultado"]]
    vistos, saida = set(), []
    for i in sorted(itens, key=lambda x: x.get(ordem, 0) or 0, reverse=True):
        if i.get(chave) not in vistos and len(saida) < limite:
            vistos.add(i.get(chave))
            saida.append(i)
    return saida


def _video(v: dict) -> str:
    img = f'<img src="{_e(v["miniatura"])}" alt="" loading="lazy">' if v.get("miniatura") else ""
    curto = " · vídeo curto" if v.get("curto") else ""
    data = f' · {_dia_mes(v["publicado"])}' if v.get("publicado") else ""
    return (f'<a class="video" href="{_e(v["link"])}" target="_blank" rel="noopener"><div class="capa">{icone("play")}{img}'
            f'<span class="vistas">{icone("olho")}{_visualizacoes(v.get("visualizacoes", 0))}</span></div>'
            f'<div class="info"><b>{_e(v["titulo"])}</b><span class="meta">{_e(v["canal"])}{data}{curto}</span></div></a>')


@app.get("/tendencias", response_class=HTMLResponse)
def tendencias():
    n = _negocio()
    busca = f"""<form class="cartao" method="post" action="/tendencias" data-carregando="Buscando vídeos populares…|Vendo o que as pessoas pesquisam…|Lendo as notícias…">
<input type="hidden" name="marca_id" value="{_e(n["id"])}">
<div class="busca"><div class="caixa">{icone("lupa")}<input type="text" id="termos-t" name="termos" placeholder="{_e(", ".join(n["termos"]) or "Assuntos do teu negócio")}" autocomplete="off"></div>
<button class="botao principal">{icone("brilho")}Pesquisar agora</button></div>
<p class="ajuda">Vazio, a pesquisa usa os assuntos do teu negócio.</p></form>"""

    p = banco.ultima_pesquisa(n["id"]) if n["id"] else None
    if not p:
        corpo = '<div class="vazio" style="margin-top:20px">Nenhuma pesquisa ainda. Clica em “Pesquisar agora”.</div>'
    else:
        r, b = p["resultado"], p["brutos"]
        alertas = "".join(
            f'<div class="alerta-cartao">{icone("alerta")}<div><div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">'
            f'{_chip("Urgência " + a["urgencia"], "u-" + a["urgencia"])}<a href="{_e(a["link"])}" target="_blank" rel="noopener">{_e(a["titulo"])}</a></div>'
            f'<p>{_e(a["por_que_comentar"])}</p><p><b>Como comentar:</b> {_e(a["sugestao"])}</p></div></div>' for a in r["alertas"])
        tend = "".join(f'<div class="tendencia-cartao"><h4>{_e(t["tema"])}</h4><p>{_e(t["por_que"])}</p>'
                       f'<p class="meta">{_e(t["como_usar"])}</p></div>' for t in r["tendencias"])
        videos = "".join(_video(v) for v in _juntar(b, "buscar_videos_populares", "link", 12, "visualizacoes"))
        relacionadas = list(dict.fromkeys(s for c in b.get("pesquisas_relacionadas", []) if isinstance(c["resultado"], list)
                                          for s in c["resultado"]))[:24]
        nuvem = "".join(f"<span>{_e(s)}</span>" for s in relacionadas)
        noticias = "".join(
            f'<a class="noticia" href="{_e(x["link"])}" target="_blank" rel="noopener">{icone("jornal")}<div><b>{_e(x["titulo"])}</b>'
            f'<span class="meta">{_e(x.get("fonte", ""))}{" · " + _dia_mes(x["data"]) if x.get("data") else ""}</span></div>{icone("externo")}</a>'
            for x in _juntar(b, "buscar_noticias", "link", 12, "data"))
        corpo = f"""<p class="meta" style="margin:14px 0 0">Última pesquisa {_e(_quando(p["criado_em"]))} · {_e(", ".join(p["termos"]))}</p>
<div class="secao" id="alertas"><h2>Notícias pra comentar</h2>{f'<div class="alertas">{alertas}</div>' if alertas else '<div class="vazio">Nenhuma notícia pede comentário agora.</div>'}</div>
<div class="secao"><h2>Em alta pro teu negócio</h2><p class="meta" style="margin:-6px 0 12px">{_e(r["resumo"])}</p>
{f'<div class="grade-tendencias">{tend}</div>' if tend else '<div class="vazio">Nada em alta encontrado.</div>'}</div>
<div class="secao"><h2>Vídeos populares · últimos 30 dias</h2>{f'<div class="grade-videos">{videos}</div>' if videos else '<div class="vazio">Nenhum vídeo encontrado.</div>'}</div>
<div class="secao"><h2>O que as pessoas pesquisam</h2>{f'<div class="nuvem">{nuvem}</div>' if nuvem else '<div class="vazio">Nada encontrado.</div>'}</div>
<div class="secao"><h2>Notícias recentes</h2>{f'<div class="noticias">{noticias}</div>' if noticias else '<div class="vazio">Nenhuma notícia encontrada.</div>'}</div>"""

    return _pagina("Tendências", "tendencias", f"""<div class="cabecalho"><div><h1>Tendências</h1>
<p>Vídeos em alta, o que as pessoas pesquisam e as notícias que tu talvez precise comentar.</p></div></div>{busca}{corpo}""",
                   alerta=False)


@app.post("/tendencias")
def pesquisar_agora(marca_id: str = Form(...), termos: str = Form("")):
    m = banco.marca(marca_id)
    if not m:
        raise HTTPException(404, "negócio não encontrado")
    lista = planejamento.termos_do_pedido(termos)
    try:
        resultado, brutos, chamada, consultas = pesquisa.pesquisar(m["diretrizes"], lista)
    except RuntimeError as e:
        return _erro("tendencias", str(e), "/tendencias")
    banco.salvar_pesquisa(marca_id, None, lista or m["diretrizes"].get("termos_pesquisa", []), resultado.model_dump(), brutos)
    banco.registrar(None, pesquisa.NOME, "pesquisou (aba Tendências)", f"{consultas} consultas pelo MCP",
                    chamada.modelo, chamada.tokens, chamada.duracao_s)
    return RedirectResponse("/tendencias", status_code=303)


# ---------- Meu negócio ----------
# Tudo o que o dono cadastra aqui vira as diretrizes da marca, que os agentes leem a cada plano (e, depois, a cada
# legenda e arte). O marcas/*.json é só a semente da primeira vez.

ESSENCIAIS = [("segmento", "o que tu vende"), ("publico", "quem compra"), ("tom_de_voz", "jeito de falar")]
COMPLETUDE = ["nome", "segmento", "cidade", "instagram", "logo", "cores", "publico", "tom_de_voz", "pilares",
              "restricoes", "chamadas", "horarios_preferidos", "termos_pesquisa"]
CORES_PADRAO = [("#4338ca", "principal"), ("#f4f4f7", "fundo"), ("#18181b", "texto")]
TONS = ["próximo e simples", "divertido", "acolhedor", "profissional e direto", "elegante"]
LOGO_TIPOS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
LOGO_MAX = 3 * 1024 * 1024
PASSOS = [("negocio", "O negócio", "loja"), ("instagram", "Instagram", "instagram"), ("visual", "Logo e cores", "paleta"),
          ("publico", "Público e tom", "agente"), ("regras", "Regras e rotina", "regra")]


def _preenchido(v) -> bool:
    return bool(v.strip()) if isinstance(v, str) else bool(v)


def _lista(txt: str, linhas: bool = False) -> list[str]:
    partes = re.split(r"[\n;]" if linhas else r"[\n;,]", txt or "")
    return list(dict.fromkeys(p.strip(" -•\t") for p in partes if p.strip(" -•\t")))


def _horarios(txt: str) -> list[str]:
    achados = (f"{int(h):02d}:{m}" for h, m in re.findall(r"\b(\d{1,2})\s*[:h]\s*(\d{2})\b", txt or "") if int(h) < 24)
    return sorted(dict.fromkeys(achados))


def _usuario_instagram(txt: str) -> str | None:
    """Aceita @perfil, perfil ou o link do perfil. Devolve '' se vazio e None se não for um usuário válido."""
    t = (txt or "").strip()
    if not t:
        return ""
    m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", t)
    u = (m.group(1) if m else t).lstrip("@").strip().strip("/")
    return u.lower() if re.fullmatch(r"[A-Za-z0-9._]{1,30}", u) else None


def _novo_id(nome: str) -> str:
    base = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:40] or "negocio"
    ids, novo, i = {m["id"] for m in banco.marcas()}, base, 2
    while novo in ids:
        novo, i = f"{base}-{i}", i + 1
    return novo


def _cores(d: dict) -> list[tuple[str, str]]:
    cores = []
    for c in d.get("cores", []):
        if m := re.search(r"#[0-9a-fA-F]{6}", c):
            cores.append((m.group(0).lower(), c.replace(m.group(0), "").strip()))
    return (cores + CORES_PADRAO[len(cores):])[:3]


def _junta(v) -> str:
    return ", ".join(v) if isinstance(v, list) else (v or "")


def _info(titulo: str, ic: str, valor, passo: str, vazio: str) -> str:
    if isinstance(valor, list) and valor:
        corpo = "<ul>" + "".join(f"<li>{_e(x)}</li>" for x in valor) + "</ul>"
    elif _preenchido(valor):
        corpo = f"<p>{_e(valor)}</p>"
    else:
        corpo = f'<a class="falta" href="/negocio/editar?passo={passo}">{icone("mais")}{vazio}</a>'
    return f'<div class="cartao info"><h3>{icone(ic)}{titulo}</h3>{corpo}</div>'


@app.get("/negocio", response_class=HTMLResponse)
def meu_negocio(salvo: str = "", ligado: str = ""):
    n = _negocio()
    if not n["id"]:
        return RedirectResponse("/negocio/editar?novo=1", status_code=303)
    d = n["d"]
    pct = round(100 * sum(_preenchido(d.get(k)) for k in COMPLETUDE) / len(COMPLETUDE))
    ig = n["instagram"]
    amostras = "".join(f'<span class="amostra"><i style="background:{h}"></i>{_e(nome or h)}</span>'
                       for h, nome in _cores(d)) if d.get("cores") else ""
    linha = " · ".join(x for x in (d.get("segmento"), d.get("cidade")) if x)
    ig_link = (f'<a class="ig-link" href="https://www.instagram.com/{_e(ig)}/" target="_blank" rel="noopener">'
               f'{icone("instagram")}@{_e(ig)}</a>' if ig else "")
    perfil = (f'<div class="cartao perfil">{_avatar(n, "avatar-grande")}<div class="perfil-texto">'
              f'<h2>{_e(n["nome"])}</h2><p class="meta">{_e(linha)}</p>{ig_link}'
              f'{f"<div class=amostras>{amostras}</div>" if amostras else ""}</div>'
              f'<a class="botao" href="/negocio/editar">{icone("lapis")}Editar</a></div>')
    cartao_ig = _cartao_instagram(n)
    infos = "".join([
        _info("Quem compra", "agente", d.get("publico"), "publico", "Contar quem é teu cliente"),
        _info("Jeito de falar", "ideia", d.get("tom_de_voz"), "publico", "Escolher o tom"),
        _info("Assuntos do perfil", "post", d.get("pilares"), "publico", "Escolher os assuntos"),
        _info("O que não pode", "regra", d.get("restricoes"), "regras", "Pôr as regras"),
        _info("Como o cliente compra", "seta", d.get("chamadas"), "regras", "Escolher as chamadas"),
        _info("Melhores horários", "relogio", d.get("horarios_preferidos"), "regras", "Escolher os horários"),
        _info("Assuntos pra pesquisar", "lupa", d.get("termos_pesquisa"), "regras", "Pôr os assuntos"),
    ])
    trocar = "".join(f'<form method="post" action="/negocio/usar" class="outro-negocio"><input type="hidden" name="marca_id" '
                     f'value="{_e(m["id"])}"><span>{_e(m["nome"])}</span><button class="botao">Abrir</button></form>'
                     for m in banco.marcas() if m["id"] != n["id"])
    aviso = (f'<div class="aviso-salvo" role="status">{icone("check")}Salvo. Os próximos planos já usam isso.</div>'
             if salvo else "")
    if ligado:
        aviso = (f'<div class="aviso-salvo" role="status">{icone("check")}Instagram ligado. Os conteúdos aprovados '
                 f'saem sozinhos na hora marcada.</div>')
    completar = "" if pct == 100 else '<a href="/negocio/editar">Completar</a>'
    corpo = f"""{aviso}<div class="cabecalho"><div><h1>Meu negócio</h1>
<p>O que os agentes sabem do teu negócio. Tudo aqui entra no plano, nas legendas e nas artes.</p></div></div>
<div class="progresso"><div class="progresso-texto"><b>Cadastro {pct}% completo</b>{completar}</div>
<div class="progresso-barra"><i style="width:{pct}%"></i></div></div>
<div class="duas-colunas negocio-topo">{perfil}{cartao_ig}</div>
{_cartao_analise(n)}
<div class="grade-info">{infos}</div>
<div class="secao"><h2>Outros negócios</h2>{trocar}
<a class="botao" href="/negocio/editar?novo=1">{icone("mais")}Cadastrar outro negócio</a></div>"""
    return _pagina("Meu negócio", "negocio", corpo, alerta=False)


def _secao_passo(chave: str, titulo: str, sub: str, campos: str, passo: str, erro: str) -> str:
    ic = next(p[2] for p in PASSOS if p[0] == chave)
    aviso = f'<p class="erro-campo">{_e(erro)}</p>' if erro and chave == passo else ""
    return (f'<section class="passo{" ativo" if chave == passo else ""}" data-passo="{chave}">'
            f'<h2>{icone(ic)}{titulo}</h2><p class="meta passo-sub">{_e(sub)}</p>{aviso}{campos}</section>')


def _form_negocio(d: dict, novo: bool, passo: str = "negocio", erro: str = "", logo_url: str = "") -> HTMLResponse:
    def v(k: str) -> str:
        return _e(_junta(d.get(k)))

    passo = passo if passo in {p[0] for p in PASSOS} else "negocio"
    indicador = "".join(f'<button type="button" class="passo-botao{" ativo" if chave == passo else ""}" data-ir="{chave}">'
                        f'<span class="num">{i}</span><span class="rot">{rot}</span></button>'
                        for i, (chave, rot, _) in enumerate(PASSOS, 1))
    cores = "".join(f'<div class="cor"><input type="color" name="cor{i}" value="{h}" aria-label="Cor {i}">'
                    f'<input type="text" name="nome_cor{i}" value="{_e(nome)}" placeholder="nome da cor" aria-label="Nome da cor {i}"></div>'
                    for i, (h, nome) in enumerate(_cores(d), 1))
    tons = "".join(f'<button type="button" class="chip-sugestao" data-campo="tom_de_voz" data-termo="{_e(t)}">{_e(t)}</button>'
                   for t in TONS)
    logo_atual = (f'<div class="logo-atual"><img src="{_e(logo_url)}" alt="Logo atual"><label class="check">'
                  f'<input type="checkbox" name="tirar_logo" value="1"> Tirar o logo</label></div>' if logo_url else "")
    restricoes = _e("\n".join(d.get("restricoes", [])))

    p1 = f"""<div class="campo"><label for="nome">Nome do negócio</label><input type="text" id="nome" name="nome" value="{v("nome")}" required maxlength="80" placeholder="Ex.: Padaria Trigo Bom"></div>
<div class="campo"><label for="segmento">O que tu vende ou faz</label><input type="text" id="segmento" name="segmento" value="{v("segmento")}" placeholder="Ex.: padaria e confeitaria de bairro"></div>
<div class="campo"><label for="cidade">Cidade <span class="opcional">opcional</span></label><input type="text" id="cidade" name="cidade" value="{v("cidade")}" placeholder="Ex.: Santa Cruz do Sul, RS"></div>"""
    p2 = f"""<div class="campo"><label for="instagram">Teu @ no Instagram</label>
<div class="com-prefixo"><span>@</span><input type="text" id="instagram" name="instagram" value="{v("instagram")}" placeholder="padariatrigobom" autocomplete="off"></div>
<p class="ajuda">Pode colar o link do perfil também. Pra publicar sozinho, liga a conta em Meu negócio, no cartão do Instagram.</p></div>"""
    p3 = f"""<div class="campo"><label for="logo">{icone("imagem")}Logo <span class="opcional">PNG, JPG ou WEBP até 3 MB</span></label>
{logo_atual}<input type="file" id="logo" name="logo" accept="image/png,image/jpeg,image/webp"></div>
<div class="campo"><span class="rotulo">{icone("paleta")}Cores da marca</span><div class="cores">{cores}</div>
<p class="ajuda">Clica no quadrado pra escolher a cor.</p></div>"""
    p4 = f"""<div class="campo"><label for="publico">Quem compra de ti</label><textarea id="publico" name="publico" rows="2" placeholder="Ex.: moradores do bairro, de 25 a 55 anos, que compram pão todo dia">{v("publico")}</textarea></div>
<div class="campo"><label for="tom_de_voz">Jeito de falar</label><textarea id="tom_de_voz" name="tom_de_voz" rows="2" placeholder="Ex.: próximo e simples, como quem conhece o cliente pelo nome">{v("tom_de_voz")}</textarea>
<div class="sugestoes">Sugestões:{tons}</div></div>
<div class="campo"><label for="pilares">Assuntos do perfil</label><input type="text" id="pilares" name="pilares" value="{v("pilares")}" placeholder="Ex.: produtos do dia, bastidores, encomendas">
<p class="ajuda">Separa com vírgula.</p></div>"""
    p5 = f"""<div class="campo"><label for="restricoes">O que não pode falar ou mostrar</label><textarea id="restricoes" name="restricoes" rows="3" placeholder="Uma regra por linha. Ex.: não falar de preço">{restricoes}</textarea></div>
<div class="campo"><label for="chamadas">Como o cliente compra</label><input type="text" id="chamadas" name="chamadas" value="{v("chamadas")}" placeholder="Ex.: encomendar pelo WhatsApp, passar na loja"></div>
<div class="campo"><label for="horarios">Melhores horários pra postar</label><input type="text" id="horarios" name="horarios" value="{v("horarios_preferidos")}" placeholder="Ex.: 07:30, 11:30, 17:30"></div>
<div class="campo"><label for="termos">Assuntos pra pesquisar</label><input type="text" id="termos" name="termos" value="{v("termos_pesquisa")}" placeholder="Ex.: padaria, pão caseiro, bolo de aniversário">
<p class="ajuda">A Pesquisa usa quando tu não diz o que pesquisar.</p></div>"""
    secoes = "".join(_secao_passo(*args, passo, erro) for args in [
        ("negocio", "O negócio", "O básico pra os agentes saberem de quem estão falando.", p1),
        ("instagram", "Instagram", "Os posts são pensados pra este perfil.", p2),
        ("visual", "Logo e cores", "O Designer usa nas artes dos posts e stories.", p3),
        ("publico", "Público e tom", "Pra cada post falar com quem compra, do jeito do negócio.", p4),
        ("regras", "Regras e rotina", "O que nunca pode sair e como o cliente chega até ti.", p5),
    ])
    titulo = "Cadastrar negócio" if novo else "Editar meu negócio"
    corpo = f"""<a class="voltar" href="/negocio">{icone("voltar")}Meu negócio</a>
<div class="cabecalho"><div><h1>{titulo}</h1>
<p>Cinco passos rápidos. Só o nome é obrigatório, o resto dá pra completar depois.</p></div></div>
<form class="cartao cadastro" method="post" action="/negocio" enctype="multipart/form-data">
<input type="hidden" name="marca_id" value="{"" if novo else _e(d.get("id", ""))}">
<div class="passos">{indicador}</div>{secoes}
<div class="cadastro-botoes"><button type="button" class="botao" data-passo-anterior>{icone("voltar")}Voltar</button>
<button type="button" class="botao principal" data-passo-proximo>Próximo</button>
<button class="botao" data-salvar>{icone("check")}Salvar</button></div>
</form>"""
    return _pagina(titulo, "negocio", corpo, alerta=False)


@app.get("/negocio/editar", response_class=HTMLResponse)
def editar_negocio(novo: str = "", passo: str = "negocio"):
    n = _negocio()
    if novo or not n["id"]:
        return _form_negocio({}, True, passo)
    return _form_negocio(n["d"], False, passo, logo_url=n["logo"])


@app.post("/negocio")
def salvar_negocio(marca_id: str = Form(""), nome: str = Form(""), segmento: str = Form(""), cidade: str = Form(""),
                   instagram: str = Form(""), publico: str = Form(""), tom_de_voz: str = Form(""), pilares: str = Form(""),
                   restricoes: str = Form(""), chamadas: str = Form(""), horarios: str = Form(""), termos: str = Form(""),
                   cor1: str = Form(""), nome_cor1: str = Form(""), cor2: str = Form(""), nome_cor2: str = Form(""),
                   cor3: str = Form(""), nome_cor3: str = Form(""), tirar_logo: str = Form(""),
                   logo: UploadFile | None = File(None)):
    atual = banco.marca(marca_id) if marca_id else None
    d = dict(atual["diretrizes"]) if atual else {}
    novo = atual is None
    pares = ((cor1, nome_cor1), (cor2, nome_cor2), (cor3, nome_cor3))
    d.update({
        "nome": nome.strip()[:80], "segmento": segmento.strip(), "cidade": cidade.strip(), "publico": publico.strip(),
        "tom_de_voz": tom_de_voz.strip(), "pilares": _lista(pilares), "restricoes": _lista(restricoes, linhas=True),
        "chamadas": _lista(chamadas), "horarios_preferidos": _horarios(horarios), "termos_pesquisa": _lista(termos),
        "cores": [f"{h.lower()} {nc.strip()}".strip() for h, nc in pares if re.fullmatch(r"#[0-9a-fA-F]{6}", h or "")],
    })
    logo_url = f'/arquivos/{d["id"]}/{d["logo"]}' if d.get("logo") and d.get("id") else ""
    if not d["nome"]:
        return _form_negocio(d, novo, "negocio", "Escreve o nome do negócio.", logo_url)
    usuario = _usuario_instagram(instagram)
    if usuario is None:
        d["instagram"] = instagram
        return _form_negocio(d, novo, "instagram",
                             "Esse @ não parece um perfil do Instagram. Usa só letras, números, ponto e _.", logo_url)
    d["instagram"] = usuario
    arquivo = None
    if logo is not None and logo.filename:
        ext = LOGO_TIPOS.get(logo.content_type or "")
        dados = logo.file.read(LOGO_MAX + 1)
        if not ext or len(dados) > LOGO_MAX:
            return _form_negocio(d, novo, "visual", "O logo precisa ser PNG, JPG ou WEBP com até 3 MB.", logo_url)
        arquivo = (ext, dados)
    d["id"] = d.get("id") or _novo_id(d["nome"])
    pasta = ARQUIVOS / d["id"]
    if (arquivo or tirar_logo) and d.get("logo"):
        (pasta / d["logo"]).unlink(missing_ok=True)
        d["logo"] = ""
    if arquivo:
        pasta.mkdir(parents=True, exist_ok=True)
        d["logo"] = f"logo-{int(time.time())}.{arquivo[0]}"
        (pasta / d["logo"]).write_bytes(arquivo[1])
    banco.salvar_marca(d["id"], d)
    banco.definir_preferencia("negocio_atual", d["id"])
    banco.registrar(None, "Dono da empresa", "cadastrou o negócio" if novo else "editou o negócio", d["nome"])
    return RedirectResponse("/negocio?salvo=1", status_code=303)


@app.post("/negocio/usar")
def usar_negocio(marca_id: str = Form(...)):
    if banco.marca(marca_id):
        banco.definir_preferencia("negocio_atual", marca_id)
    return RedirectResponse("/negocio", status_code=303)


# ---------- Produção (Copywriter, Designer e Revisor) ----------
# Ao aprovar o plano, a semana 1 entra na fila. Cada conteúdo aparece como vai ficar no Instagram (post no celular,
# story na tela vertical, grade do perfil e calendário). O dono aprova um por um ou todos; aprovado = agendado.

STATUS_CONTEUDO = {"na fila": "Na fila", "produzindo": "Produzindo", "aguardando": "Esperando aprovação",
                   "agendado": "Agendado", "publicando": "Publicando", "publicado": "Publicado",
                   "atrasado": "Atrasado", "erro": "Erro"}
EM_ANDAMENTO = ("na fila", "produzindo", "publicando")
FORMATO_ROTULO = {"imagem única": "Foto", "carrossel": "Carrossel", "reels": "Reels", "story": "Story"}
VIDEO_TIPOS = {"video/mp4": "mp4", "video/quicktime": "mov"}
VIDEO_MAX = 300 * 1024 * 1024
IG_ACOES = ('<svg viewBox="0 0 24 24" class="ig-ic" aria-hidden="true"><path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/></svg>'
            '<svg viewBox="0 0 24 24" class="ig-ic" aria-hidden="true"><path d="M20 12a8 8 0 0 1-11.6 7.1L4 20l1-4.2A8 8 0 1 1 20 12z"/></svg>'
            '<svg viewBox="0 0 24 24" class="ig-ic" aria-hidden="true"><path d="M21 3L10 14M21 3l-7 18-4-7-7-4z"/></svg>'
            '<svg viewBox="0 0 24 24" class="ig-ic salvar" aria-hidden="true"><path d="M6 3h12v18l-6-4-6 4z"/></svg>')


def _planejados(da_semana: list) -> str:
    return f'<div class="grade-semana">{"".join(_cartao_conteudo(i) for i in da_semana)}</div>'


def _status_conteudo(s: str) -> str:
    return _chip(STATUS_CONTEUDO.get(s, s), "c-" + s.replace(" ", "-"))


def _jpgs(c: dict) -> list[str]:
    return [f"/arquivos/{a}" for a in c["arquivos"] if a.endswith(".jpg")]


def _capa(c: dict) -> str:
    j = _jpgs(c)
    return j[0] if j else ""


def _hora_c(c: dict) -> str:
    return f'{c["planejado"]["data"]}T{c["planejado"].get("horario", "")}'


def _quando_c(c: dict) -> str:
    item = c["planejado"]
    d = date.fromisoformat(item["data"])
    return f'{DIAS[d.weekday()][:3]}, {_dia_mes(item["data"])} · {item.get("horario", "")}'


def _miniatura(c: dict, vertical: bool) -> str:
    v = " vertical" if vertical else ""
    if c["status"] in ("na fila", "produzindo"):
        msg = "Os agentes estão fazendo" if c["status"] == "produzindo" else "Na fila"
        return f'<div class="miniatura vazia{v}"><div class="giro pequeno"></div><span>{msg}</span></div>'
    if _capa(c):
        alt = _e((c["design"] or {}).get("alt", ""))
        return f'<img class="miniatura{v}" src="{_capa(c)}" alt="{alt}" loading="lazy">'
    return f'<div class="miniatura vazia{v}"><span>{_e(c["erro"] or "Sem arte")}</span></div>'


def _cartao_producao(c: dict) -> str:
    f = artes.formato_de(c["planejado"])
    story = f == "story"
    extra = f" · {len(_jpgs(c))} lâminas" if f == "carrossel" and len(_jpgs(c)) > 1 else ""
    return (f'<a class="producao-cartao" href="/conteudos/{c["id"]}">{_miniatura(c, f in ("story", "reels"))}'
            f'<div class="producao-info"><div class="conteudo-topo">'
            f'{_chip(FORMATO_ROTULO[f] + extra, "t-story" if story else "t-post", "story" if story else "post")}'
            f'{_status_conteudo(c["status"])}</div><h4>{_e(c["planejado"].get("tema", ""))}</h4>'
            f'<span class="hora">{icone("relogio")}{_e(_quando_c(c))}</span></div></a>')


def _usuario_ig(marca_id: str) -> str:
    con = banco.conexao(marca_id) if marca_id else None
    m = banco.marca(marca_id) if marca_id else None
    return (con or {}).get("usuario") or ((m or {}).get("diretrizes") or {}).get("instagram") or "teuperfil"


def _grade_perfil(feed: list, stories: list, marca_id: str) -> str:
    usuario = _usuario_ig(marca_id)
    circulos = "".join(f'<a class="story-circulo" href="/conteudos/{c["id"]}"><span><img src="{_capa(c)}" alt=""></span>'
                       f'<small>{_e(_dia_mes(c["planejado"]["data"]))}</small></a>'
                       for c in sorted(stories, key=_hora_c) if _capa(c))
    itens = []
    for c in sorted(feed, key=_hora_c, reverse=True):
        f = artes.formato_de(c["planejado"])
        marca = icone("play") if f == "reels" else icone("post") if f == "carrossel" else ""
        img = f'<img src="{_capa(c)}" alt="">' if _capa(c) else '<span class="giro pequeno"></span>'
        itens.append(f'<a class="grade-item" href="/conteudos/{c["id"]}" title="{_e(c["planejado"].get("tema", ""))}">'
                     f'{img}{f"<span class=grade-marca>{marca}</span>" if marca else ""}</a>')
    return (f'<div class="perfil-ig"><div class="perfil-ig-topo"><b>@{_e(usuario)}</b>'
            f'<span class="meta">Como a semana fica no perfil, do mais novo pro mais antigo</span></div>'
            f'{f"<div class=stories-linha>{circulos}</div>" if circulos else ""}'
            f'<div class="grade-ig">{"".join(itens) or "<p class=meta>Sem post no feed nesta semana.</p>"}</div></div>')


def _calendario(p: dict, semana: int, conteudos: list) -> str:
    datas = diretor.datas_do_periodo(p["inicio"], p["semanas"])[7 * (semana - 1): 7 * semana]
    colunas = []
    for d in datas:
        do_dia = sorted((c for c in conteudos if c["planejado"]["data"] == d.isoformat()),
                        key=lambda c: c["planejado"].get("horario", ""))
        itens = "".join(
            f'<a class="cal-item f-{"story" if artes.formato_de(c["planejado"]) == "story" else "post"}" href="/conteudos/{c["id"]}">'
            f'<b>{_e(c["planejado"].get("horario", ""))}</b><span>{FORMATO_ROTULO[artes.formato_de(c["planejado"])]}</span>'
            f'<small>{_e(c["planejado"].get("tema", ""))}</small>{_status_conteudo(c["status"])}</a>' for c in do_dia)
        colunas.append(f'<div class="cal-dia{" hoje" if d == date.today() else ""}"><div class="cal-topo">'
                       f'<b>{DIAS[d.weekday()][:3]}</b><span>{d.day} {MESES[d.month - 1]}</span></div>'
                       f'{itens or "<span class=cal-livre>Livre</span>"}</div>')
    return f'<div class="calendario">{"".join(colunas)}</div>'


def _semana_producao(p: dict, semana: int, conteudos: list, da_semana: list) -> str:
    if not conteudos:
        return (f'<div class="cartao produzir"><div><b>Esta semana ainda não foi produzida.</b>'
                f'<p class="meta">O Copywriter, o Designer e o Revisor fazem o texto e a arte de cada conteúdo. '
                f'Leva alguns minutos.</p></div><form method="post" action="/planos/{p["id"]}/produzir">'
                f'<input type="hidden" name="semana" value="{semana}"><button class="botao principal">'
                f'{icone("brilho")}Produzir a semana {semana}</button></form></div>{_planejados(da_semana)}')
    feed = [c for c in conteudos if artes.formato_de(c["planejado"]) != "story"]
    stories = [c for c in conteudos if artes.formato_de(c["planejado"]) == "story"]
    return (f'<div class="vistas" role="tablist">'
            f'<button type="button" class="vista ativa" data-vista="posts">{icone("post")}Posts</button>'
            f'<button type="button" class="vista" data-vista="grade">{icone("instagram")}Grade do perfil</button>'
            f'<button type="button" class="vista" data-vista="calendario">{icone("calendario")}Calendário</button></div>'
            f'<div class="painel-vista ativa" data-painel="posts"><div class="grade-producao">'
            f'{"".join(_cartao_producao(c) for c in conteudos)}</div></div>'
            f'<div class="painel-vista" data-painel="grade">{_grade_perfil(feed, stories, p["marca_id"])}</div>'
            f'<div class="painel-vista" data-painel="calendario">{_calendario(p, semana, conteudos)}</div>')


def _barra_producao(p: dict, produzidos: list) -> str:
    esperando = [c for c in produzidos if c["status"] == "aguardando"]
    if not esperando:
        return ""
    n = len(esperando)
    rotulo = "1 conteúdo esperando" if n == 1 else f"{n} conteúdos esperando"
    return (f'<form class="barra-aprovacao" method="post" action="/planos/{p["id"]}/aprovar-todos"><div class="barra-linha">'
            f'<div class="barra-texto"><b>{rotulo} tua aprovação</b><span>Abre cada um pra ver como fica no Instagram, '
            f'ou aprova todos de uma vez.</span></div><div class="barra-botoes"><button class="botao principal">'
            f'{icone("check")}Aprovar todos e agendar</button></div></div></form>')


@app.post("/planos/{plano_id}/produzir")
def produzir_semana(plano_id: int, semana: int = Form(1)):
    p = banco.plano(plano_id)
    if not p or p["status"] != "aprovado":
        raise HTTPException(404, "plano aprovado não encontrado")
    producao.produzir_semana(plano_id, semana)
    return RedirectResponse(f"/planos/{plano_id}?semana={semana}", status_code=303)


@app.post("/planos/{plano_id}/aprovar-todos")
def aprovar_todos(plano_id: int):
    p = banco.plano(plano_id)
    if not p:
        raise HTTPException(404, "plano não encontrado")
    n = 0
    for c in banco.conteudos_do_plano(plano_id):
        if c["status"] == "aguardando":
            banco.atualizar_conteudo(c["id"], status="agendado")
            n += 1
    if n:
        banco.registrar(p["thread_id"], "Dono da empresa", "aprovou e agendou", f"{n} conteúdo(s) de uma vez")
    return RedirectResponse(f"/planos/{plano_id}", status_code=303)


# ---------- um conteúdo ----------

def _avatar_ig(marca_id: str) -> str:
    con = banco.conexao(marca_id)
    if con and con.get("foto"):
        return f'<img src="{_e(con["foto"])}" alt="">'
    m = banco.marca(marca_id)
    d = (m or {}).get("diretrizes", {})
    if d.get("logo"):
        return f'<img src="/arquivos/{_e(marca_id)}/{_e(d["logo"])}" alt="">'
    return f'<span>{_e((d.get("nome") or "?")[:1].upper())}</span>'


def _previa(c: dict, f: str) -> str:
    usuario, avatar = _e(_usuario_ig(c["marca_id"])), _avatar_ig(c["marca_id"])
    texto = c["texto"] or {}
    jpgs = _jpgs(c)
    if f == "story":
        img = f'<img src="{jpgs[0]}" alt="{_e((c["design"] or {}).get("alt", ""))}">' if jpgs else ""
        return (f'<div class="celular vertical"><div class="story-barra"><i></i></div><div class="story-topo">'
                f'<span class="ig-avatar">{avatar}</span><b>{usuario}</b><span>agora</span></div>{img}</div>')
    legenda = _e(texto.get("legenda", ""))
    tags = " ".join(f"#{_e(h)}" for h in texto.get("hashtags") or [])
    resumo = _e(texto.get("legenda", "")[:125]) + ("…" if len(texto.get("legenda", "")) > 125 else "")
    caixa = (f'<details class="ig-legenda"><summary><b>{usuario}</b> <span class="resumo">{resumo} '
             f'<span class="mais">mais</span></span></summary><p>{legenda}</p><p class="ig-tags">{tags}</p></details>')
    if f == "reels":
        video = next((f"/arquivos/{a}" for a in c["arquivos"] if a.endswith(".mp4")), "")
        midia = (f'<video src="{video}" poster="{jpgs[0] if jpgs else ""}" controls muted loop playsinline preload="metadata">'
                 f'</video>' if video else "")
        return (f'<div class="celular vertical reels">{midia}<div class="reels-texto"><div class="story-topo">'
                f'<span class="ig-avatar">{avatar}</span><b>{usuario}</b></div><p>{resumo}</p></div></div>'
                f'<div class="cartao legenda-reels">{caixa}</div>')
    alt = _e((c["design"] or {}).get("alt", ""))
    imgs = "".join(f'<img src="{j}" alt="{alt if i == 0 else ""}">' for i, j in enumerate(jpgs))
    contador = f'<span class="carrossel-contador">1/{len(jpgs)}</span>' if len(jpgs) > 1 else ""
    pontos = (f'<div class="carrossel-pontos">{"".join("<i></i>" for _ in jpgs)}</div>' if len(jpgs) > 1 else "")
    return (f'<div class="celular"><div class="ig-topo"><span class="ig-avatar">{avatar}</span><b>{usuario}</b></div>'
            f'<div class="ig-midia"><div class="carrossel-trilho">{imgs}</div>{contador}</div>'
            f'<div class="ig-acoes">{IG_ACOES}</div>{pontos}{caixa}'
            f'<p class="ig-data">{_e(_dia_mes(c["planejado"]["data"]))}</p></div>')


def _detalhes_texto(c: dict, f: str) -> str:
    t = c["texto"] or {}
    partes = []
    if f == "story":
        partes.append(f'<p><b>Na tela:</b> {_e(t.get("titulo_arte", ""))}</p>'
                      + (f'<p><b>Ação:</b> {_e(t.get("apoio_arte", ""))}</p>' if t.get("apoio_arte") else "")
                      + '<p class="meta">Story publicado pela API não tem legenda, enquete nem link.</p>')
    else:
        tags = " ".join(f"#{h}" for h in t.get("hashtags") or [])
        partes.append(f'<div class="legenda-texto">{_e(t.get("legenda", ""))}</div><p class="ig-tags">{_e(tags)}</p>'
                      f'<p class="meta">{len(t.get("legenda", ""))} caracteres · gancho nos primeiros 125</p>')
    if t.get("laminas"):
        partes.append("<h4>Lâminas</h4><ol class='lista-numerada'>" + "".join(
            f'<li><b>{_e(x["titulo"])}</b>{"<br>" + _e(x["texto"]).replace(chr(10), "<br>") if x["texto"] else ""}</li>' for x in t["laminas"]) + "</ol>")
    if t.get("cenas"):
        partes.append("<h4>Cenas do Reels</h4><ol class='lista-numerada'>" + "".join(
            f'<li><b>{_e(x["texto_na_tela"])}</b> · {x["duracao_s"]} s<br><span class="meta">{_e(x["o_que_mostrar"])}</span></li>'
            for x in t["cenas"]) + "</ol>")
    return "".join(partes)


def _detalhes_revisao(c: dict) -> str:
    r = c["revisao"]
    if not r:
        return '<p class="meta">Ainda não revisado.</p>'
    ok = r["resultado"] == "aprovado"
    chip = _chip("Aprovado pelo Revisor" if ok else "Com observação", "c-agendado" if ok else "c-atrasado")
    voltas = f' · {c["voltas"]} volta(s) de ajuste' if c["voltas"] else ""
    obs = f'<p>{_e(r["observacao"])}</p>' if r.get("observacao") else ""
    probs = "".join(f'<li><b>{_e(x["onde"])}:</b> {_e(x["o_que"])} <span class="meta">({_e(x["quem"])})</span></li>'
                    for x in r.get("problemas") or [])
    corr = "".join(f'<li>“{_e(x["antes"])}” → “{_e(x["depois"])}”</li>' for x in r.get("correcoes_diretas") or [])
    return (f'<p>{chip}<span class="meta">{voltas}</span></p>{obs}'
            + (f'<p class="meta" style="margin-top:10px">O que ainda vê:</p><ul class="lista">{probs}</ul>' if probs else "")
            + (f'<p class="meta" style="margin-top:10px">Corrigiu direto:</p><ul class="lista">{corr}</ul>' if corr else ""))


def _acoes_conteudo(c: dict, f: str, erro: str) -> tuple[str, str]:
    """(barra de baixo, cartão extra) conforme o status."""
    cid, s = c["id"], c["status"]
    con = banco.conexao(c["marca_id"])
    quando = _quando_c(c)
    if s in EM_ANDAMENTO:
        msg = "Publicando no Instagram…" if s == "publicando" else "Os agentes estão fazendo este conteúdo…"
        return f'<div class="barra-aprovacao"><div class="barra-linha"><div class="barra-texto"><b>{msg}</b><span>A página atualiza sozinha.</span></div></div></div>', ""
    if s == "aguardando":
        refs = banco.referencias(c["marca_id"], "post")
        opcoes = "".join(f'<option value="{r["id"]}">{_e(r["descricao"] or Path(r["arquivo"]).name)}</option>' for r in refs)
        sel = (f'<label class="campo-linha">Estilo de um post que tu gosta <select name="referencia"><option value="">Nenhum</option>'
               f'{opcoes}</select></label>' if refs else "")
        aviso = '<p class="erro-campo">Escreve o que tu quer mudar.</p>' if erro else ""
        barra = f"""<form class="barra-aprovacao" method="post" action="/conteudos/{cid}/aprovar">
<div class="painel-ajuste" {"" if erro else "hidden"}>{aviso}
<div class="alvos"><label class="check"><input type="radio" name="alvo" value="ambos" checked> Texto e arte</label>
<label class="check"><input type="radio" name="alvo" value="copywriter"> Só o texto</label>
<label class="check"><input type="radio" name="alvo" value="designer"> Só a arte</label>{sel}</div>
<div class="linha"><textarea name="feedback" rows="2" placeholder="Ex.: troca a foto pela do balcão; deixa a legenda mais curta"></textarea>
<button class="botao principal" formaction="/conteudos/{cid}/ajuste">Enviar</button></div></div>
<div class="barra-linha"><div class="barra-texto"><b>Esse conteúdo está esperando tua aprovação</b><span>Aprovado, ele fica agendado pra {_e(quando)}.</span></div>
<div class="barra-botoes"><button type="button" class="botao" data-abrir-ajuste>{icone("lapis")}Pedir ajuste</button>
<button class="botao principal">{icone("check")}Aprovar e agendar</button></div></div></form>"""
        return barra, ""
    publicar = (f'<button class="botao principal" formaction="/conteudos/{cid}/publicar">{icone("instagram")}Publicar agora</button>'
                if con else f'<a class="botao" href="/instagram">{icone("instagram")}Ligar o Instagram</a>')
    voltar = f'<button class="botao" formaction="/conteudos/{cid}/desagendar">{icone("voltar")}Voltar pra aprovação</button>'
    if s == "agendado":
        sub = f"Sai sozinho no Instagram @{_e(con['usuario'])} com o PC ligado." if con else \
            "Liga o Instagram pra ele sair sozinho na hora marcada."
        texto = f"<b>Agendado pra {_e(quando)}</b><span>{sub}</span>"
    elif s == "publicado":
        ver = f'<a class="botao principal" href="{_e(c["link"])}" target="_blank" rel="noopener">{icone("externo")}Ver no Instagram</a>' if c["link"] else ""
        return (f'<div class="barra-aprovacao"><div class="barra-linha"><div class="barra-texto"><b>Publicado</b>'
                f'<span>{_e(_quando(c["publicado_em"])) if c["publicado_em"] else ""}</span></div><div class="barra-botoes">{ver}</div></div></div>'), ""
    elif s == "erro" and not c["revisao"]:
        return (f'<form class="barra-aprovacao" method="post" action="/conteudos/{cid}/tentar"><div class="barra-linha">'
                f'<div class="barra-texto"><b>A produção deu erro</b><span>{_e(c["erro"] or "")}</span></div>'
                f'<div class="barra-botoes"><button class="botao principal">{icone("refazer")}Tentar de novo</button></div></div></form>'), ""
    else:  # atrasado ou erro na publicação
        texto = f'<b>{"Passou da hora" if s == "atrasado" else "Não deu pra publicar"}</b><span>{_e(c["erro"] or "")}</span>'
    barra = (f'<form class="barra-aprovacao" method="post" action="/conteudos/{cid}/desagendar"><div class="barra-linha">'
             f'<div class="barra-texto">{texto}</div><div class="barra-botoes">{voltar}{publicar}</div></div></form>')
    return barra, ""


@app.get("/conteudos/{conteudo_id}", response_class=HTMLResponse)
def ver_conteudo(conteudo_id: int, erro: str = ""):
    c = banco.conteudo(conteudo_id)
    if not c:
        raise HTTPException(404, "conteúdo não encontrado")
    p = banco.plano(c["plano_id"])
    item, f = c["planejado"], artes.formato_de(c["planejado"])
    design = c["design"] or {}
    barra, _ = _acoes_conteudo(c, f, erro)
    previa = (_previa(c, f) if c["arquivos"] else
              f'<div class="celular{" vertical" if f in ("story", "reels") else ""} vazio-celular">'
              f'<div class="giro"></div><p>{"Os agentes estão fazendo este conteúdo" if c["status"] in EM_ANDAMENTO else _e(c["erro"] or "")}</p></div>')
    arte = (f'<p>Modelo <b>{_e(design.get("modelo", ""))}</b> · fonte {_e(design.get("fonte", ""))} · fundo {_e(design.get("fundo", ""))}'
            f'{" · com foto" if design.get("foto") else ""}</p><p class="meta">{_e(design.get("por_que", ""))}</p>'
            f'<p class="meta">Texto alternativo: {_e(design.get("alt", ""))}</p>') if design else '<p class="meta">Ainda sem arte.</p>'
    video = ""
    if f == "reels" and c["status"] in ("aguardando", "agendado", "atrasado"):
        atual = "Tá usando o teu vídeo." if c["video_dono"] else "O vídeo foi montado com as cenas e as fotos do negócio."
        video = (f'<div class="cartao"><h3>{icone("play")}Vídeo do Reels</h3><p class="meta">{atual} Se tu filmou seguindo as cenas, '
                 f'manda o teu vídeo (MP4 ou MOV, até 90 s) e ele entra no lugar.</p>'
                 f'<form method="post" action="/conteudos/{c["id"]}/video" enctype="multipart/form-data" class="linha-upload">'
                 f'<input type="file" name="video" accept="video/mp4,video/quicktime" required>'
                 f'<button class="botao">{icone("mais")}Usar meu vídeo</button></form></div>')
    pedido = json.loads(c["feedback"]) if c["feedback"] else {}
    teu = f'<p class="meta"><b>Teu último pedido:</b> {_e(pedido["texto"])}</p>' if pedido.get("texto") else ""
    corpo = f"""<a class="voltar" href="/planos/{p["id"]}?semana={c["semana"]}">{icone("voltar")}Plano · semana {c["semana"]}</a>
<div class="cabecalho"><div><span class="sobretitulo">{FORMATO_ROTULO[f]} · {_e(_quando_c(c))}</span>
<h1>{_e(item.get("tema", ""))}</h1><p>{_e(item.get("ideia", ""))}</p></div>{_status_conteudo(c["status"])}</div>
<div class="conteudo-layout"><div class="coluna-previa">{previa}</div>
<div class="coluna-detalhes">
<div class="cartao"><h3>{icone("lapis")}Texto · Copywriter</h3>{_detalhes_texto(c, f) if c["texto"] else '<p class="meta">Ainda sem texto.</p>'}</div>
<div class="cartao"><h3>{icone("paleta")}Arte · Designer</h3>{arte}</div>
<div class="cartao"><h3>{icone("check")}Revisão · Revisor</h3>{_detalhes_revisao(c)}{teu}</div>
{video}
<div class="cartao"><h3>{icone("calendario")}No plano</h3><p><b>Chamada:</b> {_e(item.get("chamada", ""))}</p>
<p class="meta">Objetivo {_e(item.get("objetivo", ""))} · pilar {_e(item.get("pilar", ""))} · origem {_e(item.get("origem", ""))}</p></div>
</div></div>"""
    return _pagina(item.get("tema", "Conteúdo"), "planejar", corpo, rodape=barra, alerta=False,
                   atualizar=c["status"] in EM_ANDAMENTO)


def _conteudo_ou_404(conteudo_id: int) -> dict:
    c = banco.conteudo(conteudo_id)
    if not c:
        raise HTTPException(404, "conteúdo não encontrado")
    return c


def _registrar_dono(c: dict, acao: str, detalhe: str | None = None) -> None:
    p = banco.plano(c["plano_id"])
    tema = c["planejado"].get("tema", "")
    banco.registrar(p["thread_id"], "Dono da empresa", acao, f"{tema}{' · ' + detalhe if detalhe else ''}")


@app.post("/conteudos/{conteudo_id}/aprovar")
def aprovar_conteudo(conteudo_id: int):
    c = _conteudo_ou_404(conteudo_id)
    if c["status"] == "aguardando":
        banco.atualizar_conteudo(conteudo_id, status="agendado", erro=None)
        _registrar_dono(c, "aprovou e agendou")
    return RedirectResponse(f"/conteudos/{conteudo_id}", status_code=303)


@app.post("/conteudos/{conteudo_id}/ajuste")
def ajustar_conteudo(conteudo_id: int, feedback: str = Form(""), alvo: str = Form("ambos"), referencia: str = Form("")):
    c = _conteudo_ou_404(conteudo_id)
    if c["status"] != "aguardando":
        return RedirectResponse(f"/conteudos/{conteudo_id}", status_code=303)
    if not feedback.strip():
        return RedirectResponse(f"/conteudos/{conteudo_id}?erro=1", status_code=303)
    ref = banco.referencia(int(referencia)) if referencia.isdigit() else None
    arquivo_ref = ref["arquivo"] if ref and ref["marca_id"] == c["marca_id"] else ""
    if arquivo_ref and alvo == "copywriter":
        alvo = "ambos"  # escolheu um post de estilo: a arte também muda
    producao.pedir_ajuste(conteudo_id, feedback, alvo, arquivo_ref)
    return RedirectResponse(f"/conteudos/{conteudo_id}", status_code=303)


@app.post("/conteudos/{conteudo_id}/desagendar")
def desagendar_conteudo(conteudo_id: int):
    c = _conteudo_ou_404(conteudo_id)
    if c["status"] in ("agendado", "atrasado", "erro") and c["revisao"]:
        banco.atualizar_conteudo(conteudo_id, status="aguardando", erro=None)
        _registrar_dono(c, "tirou do agendamento")
    return RedirectResponse(f"/conteudos/{conteudo_id}", status_code=303)


def _publicar_em_segundo_plano(conteudo_id: int) -> None:
    try:
        publicador.publicar(conteudo_id)
    except Exception:  # noqa: BLE001 — o motivo fica no conteúdo
        pass


@app.post("/conteudos/{conteudo_id}/publicar")
def publicar_agora(conteudo_id: int):
    c = _conteudo_ou_404(conteudo_id)
    if c["status"] in ("agendado", "atrasado", "erro") and c["revisao"] and banco.conexao(c["marca_id"]):
        _registrar_dono(c, "mandou publicar agora")
        threading.Thread(target=_publicar_em_segundo_plano, args=(conteudo_id,), daemon=True).start()
        time.sleep(0.6)  # dá tempo do status virar "publicando" antes de mostrar a página
    return RedirectResponse(f"/conteudos/{conteudo_id}", status_code=303)


@app.post("/conteudos/{conteudo_id}/tentar")
def tentar_conteudo(conteudo_id: int):
    c = _conteudo_ou_404(conteudo_id)
    if c["status"] == "erro":
        producao.tentar_de_novo(conteudo_id)
    return RedirectResponse(f"/conteudos/{conteudo_id}", status_code=303)


@app.post("/conteudos/{conteudo_id}/video")
def enviar_video(conteudo_id: int, video: UploadFile = File(...)):
    c = _conteudo_ou_404(conteudo_id)
    ext = VIDEO_TIPOS.get(video.content_type or "") or (Path(video.filename or "").suffix.lower().lstrip(".")
                                                         if Path(video.filename or "").suffix.lower() in (".mp4", ".mov") else None)
    if artes.formato_de(c["planejado"]) != "reels" or not ext:
        return _erro("planejar", "Manda um vídeo MP4 ou MOV.", f"/conteudos/{conteudo_id}")
    pasta = ARQUIVOS / c["marca_id"] / "videos"
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{conteudo_id}-{int(time.time())}.{ext}"
    tamanho = 0
    with open(destino, "wb") as saida:
        while bloco := video.file.read(1024 * 1024):
            tamanho += len(bloco)
            if tamanho > VIDEO_MAX:
                saida.close()
                destino.unlink(missing_ok=True)
                return _erro("planejar", "O vídeo passa de 300 MB.", f"/conteudos/{conteudo_id}")
            saida.write(bloco)
    banco.atualizar_conteudo(conteudo_id, video_dono=destino.relative_to(ARQUIVOS).as_posix(),
                             status="aguardando" if c["status"] == "agendado" else c["status"])
    _registrar_dono(c, "mandou o vídeo do Reels")
    producao.remontar(conteudo_id)
    return RedirectResponse(f"/conteudos/{conteudo_id}", status_code=303)


# ---------- Referências ----------
# Fotos reais do negócio (o Designer escolhe entre elas) e posts que o dono gosta (o Designer só usa quando o dono
# escolhe um no pedido de ajuste). Os modelos de arte aparecem com as cores da marca.

REF_TIPOS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
REF_MAX = 10 * 1024 * 1024


def _item_ref(r: dict) -> str:
    desc = _e(r["descricao"]) if r["descricao"] else '<span class="meta">Sem descrição</span>'
    return (f'<figure class="ref-item"><img src="/arquivos/{_e(r["arquivo"])}" alt="{_e(r["descricao"])}" loading="lazy">'
            f'<figcaption>{desc}</figcaption><form method="post" action="/referencias/{r["id"]}/apagar">'
            f'<button class="botao pequeno">Tirar</button></form></figure>')


@app.get("/referencias", response_class=HTMLResponse)
def tela_referencias():
    n = _negocio()
    if not n["id"]:
        return RedirectResponse("/negocio/editar?novo=1", status_code=303)
    fotos, posts = banco.referencias(n["id"], "foto"), banco.referencias(n["id"], "post")
    foto_amostra = Path(fotos[0]["arquivo"]).name if fotos else ""
    amostras = artes.amostras(n["d"], lambda nome: f'/arquivos/{n["id"]}/referencias/{nome}' if nome else "", n["logo"],
                              foto_amostra)
    grupos = {}
    for formato, nome, descricao, html, (w, h) in amostras:
        grupos.setdefault(formato, []).append(
            f'<figure class="amostra-arte{" vertical" if h > w * 1.4 else ""}"><div class="amostra-moldura">'
            f'<iframe srcdoc="{_e(html)}" title="Modelo {_e(nome)}" loading="lazy" tabindex="-1" scrolling="no"></iframe></div>'
            f'<figcaption><b>{_e(nome)}</b><span>{_e(descricao)}</span></figcaption></figure>')
    modelos = "".join(f'<h3 class="grupo-modelos">{_e(FORMATO_ROTULO[f])}</h3><div class="grade-amostras">{"".join(v)}</div>'
                      for f, v in grupos.items())

    def envio(tipo: str, rotulo: str, dica: str, multiplo: bool) -> str:
        return (f'<form class="envio-ref" method="post" action="/referencias" enctype="multipart/form-data">'
                f'<input type="hidden" name="tipo" value="{tipo}">'
                f'<input type="file" name="arquivos" accept="image/png,image/jpeg,image/webp" {"multiple" if multiplo else ""} required>'
                f'<input type="text" name="descricao" placeholder="{_e(dica)}" maxlength="140">'
                f'<button class="botao principal">{icone("mais")}{rotulo}</button></form>')

    corpo = f"""<div class="cabecalho"><div><h1>Referências</h1>
<p>O que o Designer usa pra montar as artes: as fotos reais do teu negócio, os posts que tu gosta e os modelos com as tuas cores.</p></div></div>
<div class="secao"><h2>{icone("imagem")}Fotos do negócio</h2>
<p class="meta">Produto, fachada, balcão, equipe. O Designer escolhe a foto que combina com cada post e usa nas cenas do Reels. A descrição ajuda ele a escolher.</p>
{envio("foto", "Enviar fotos", "O que aparece na foto (ex.: pão de milho no balcão)", True)}
<div class="grade-refs">{"".join(_item_ref(r) for r in fotos) or '<div class="vazio">Nenhuma foto ainda. Sem foto, as artes saem só com as cores da marca.</div>'}</div></div>
<div class="secao"><h2>{icone("post")}Posts que tu gosta</h2>
<p class="meta">Print de post de outro perfil. O Designer só segue o estilo quando tu escolhe um deles no pedido de ajuste.</p>
{envio("post", "Enviar post", "O que tu gosta nele (ex.: fundo claro e letra grande)", False)}
<div class="grade-refs">{"".join(_item_ref(r) for r in posts) or '<div class="vazio">Nenhum post de referência ainda.</div>'}</div></div>
<div class="secao"><h2>{icone("paleta")}Modelos de arte com as tuas cores</h2>
<p class="meta">O Designer escolhe entre estes modelos, a fonte, a cor do fundo e a foto. Mudou as cores em Meu negócio, os modelos mudam junto.</p>
{modelos}</div>"""
    return _pagina("Referências", "referencias", corpo, alerta=False)


@app.post("/referencias")
def enviar_referencias(tipo: str = Form(...), descricao: str = Form(""), arquivos: list[UploadFile] = File(...)):
    n = _negocio()
    if not n["id"] or tipo not in ("foto", "post"):
        raise HTTPException(400, "pedido inválido")
    pasta = ARQUIVOS / n["id"] / "referencias"
    pasta.mkdir(parents=True, exist_ok=True)
    for arq in arquivos:
        ext = REF_TIPOS.get(arq.content_type or "")
        dados = arq.file.read(REF_MAX + 1)
        if not ext or len(dados) > REF_MAX:
            return _erro("referencias", "As imagens precisam ser PNG, JPG ou WEBP com até 10 MB.", "/referencias")
        nome = f"{tipo}-{int(time.time() * 1000)}-{secrets.token_hex(3)}.{ext}"
        (pasta / nome).write_bytes(dados)
        banco.salvar_referencia(n["id"], tipo, f'{n["id"]}/referencias/{nome}', descricao.strip()[:140])
    banco.registrar(None, "Dono da empresa", "enviou referências", f"{len(arquivos)} {'foto(s)' if tipo == 'foto' else 'post(s)'}")
    return RedirectResponse("/referencias", status_code=303)


@app.post("/referencias/{ref_id}/apagar")
def apagar_referencia(ref_id: int):
    r = banco.referencia(ref_id)
    if r:
        (ARQUIVOS / r["arquivo"]).unlink(missing_ok=True)
        banco.apagar_referencia(ref_id)
    return RedirectResponse("/referencias", status_code=303)


# ---------- Análise da semana (Analista) ----------
# O dono clica no botão, uma vez por semana. O relatório fica salvo e o Diretor usa o mais novo no próximo plano.

ESPERA_ANALISE = "Lendo os números do teu Instagram…|O Analista está comparando os posts…|Escrevendo o relatório da semana…"
METRICAS = [("alcance", "Alcance"), ("visualizacoes", "Visualizações"), ("curtidas", "Curtidas"),
            ("comentarios", "Comentários"), ("salvamentos", "Salvamentos"), ("compartilhamentos", "Compart.")]


def _n(v, pct: bool = False) -> str:
    if v is None:
        return "não veio"
    s = f"{v:,.1f}" if isinstance(v, float) and not v.is_integer() else f"{int(v):,}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".") + ("%" if pct else "")


def _falta_analise(ultimo: dict | None) -> bool:
    return not ultimo or datetime.now() - datetime.fromisoformat(ultimo["criado_em"]) >= timedelta(days=7)


def _botao_analise(n: dict, texto: str = "Analisar a semana") -> str:
    return (f'<form method="post" action="/analise" class="form-analise" data-carregando="{ESPERA_ANALISE}">'
            f'<input type="hidden" name="marca_id" value="{_e(n["id"])}">'
            f'<label for="seguidores">Seguidores hoje <span class="opcional">opcional</span></label>'
            f'<input type="number" id="seguidores" name="seguidores" min="0" inputmode="numeric" placeholder="Ex.: 1250">'
            f'<button class="botao principal">{icone("tendencia")}{texto}</button></form>')


def _cartao_analise(n: dict) -> str:
    if not banco.conexao(n["id"]):
        return ""
    ultimos = banco.relatorios(n["id"], 1)
    if not ultimos:
        texto = "<p>O Analista lê os números dos teus posts e diz o que funcionou. Uma vez por semana basta.</p>"
    else:
        quando = _quando(ultimos[0]["criado_em"])
        texto = (f'<p>Última análise: {_e(quando)}. {"Já dá pra fazer a desta semana." if _falta_analise(ultimos[0]) else "A desta semana está feita."}</p>')
    return (f'<div class="cartao ig-cartao secao"><h3>{icone("tendencia")}Análise da semana</h3>{texto}'
            f'<a class="botao{" principal" if _falta_analise(ultimos[0] if ultimos else None) else ""}" href="/analise">'
            f'{"Analisar a semana" if _falta_analise(ultimos[0] if ultimos else None) else "Ver o relatório"}</a></div>')


def _post_do_relatorio(titulo: str, p: dict | None, por_que: str) -> str:
    if not p:
        return ""
    legenda = _e((p["legenda"] or "Sem legenda").split("\n")[0][:90])
    parcial = " · números ainda parciais" if p["parcial"] else ""
    link = (f'<a href="{_e(p["link"])}" target="_blank" rel="noopener">{legenda}</a>' if (p["link"] or "").startswith("https://") else legenda)
    return (f'<div class="tendencia-cartao"><p class="meta">{titulo} · {_e(p["formato"])} · {_dia_mes(p["publicado_em"])}{parcial}</p>'
            f'<h4>{link}</h4><p>{_e(por_que)}</p></div>')


def _relatorio_html(r: dict) -> str:
    res, dados = r["resultado"], r["dados"]
    posts, s = {p["n"]: p for p in dados["posts"]}, dados["semana"]
    numeros = "".join(f'<div class="numero"><div><b>{_n(v, pct)}</b><span>{rot}</span></div></div>' for rot, v, pct in (
        ("posts na semana", s["posts"], False), ("alcance somado", s["alcance"], False),
        ("engajamento médio", s["taxa_engajamento_media"], True))) if s["posts"] else ""
    cartoes = (_post_do_relatorio("Melhor", posts.get(dados["melhor"]), res["por_que_melhor"])
               + _post_do_relatorio("Pior", posts.get(dados["pior"]), res["por_que_pior"]))
    recs = "".join(f"<li>{_e(x)}</li>" for x in res["recomendacoes"])
    cab = "".join(f"<th>{rot}</th>" for _, rot in METRICAS)
    linhas = "".join(
        f'<tr{" class=da-semana" if p["na_semana"] else ""}><td>{_dia_mes(p["publicado_em"])}{"*" if p["parcial"] else ""}</td><td>{_e(p["formato"])}</td>'
        + "".join(f"<td>{_n(p[k])}</td>" for k, _ in METRICAS) + f'<td>{_n(p["taxa_engajamento"], True)}</td></tr>'
        for p in dados["posts"] if p["publicado_em"])
    seg = f' · {_n(r["seguidores"])} seguidores (informado por ti)' if r["seguidores"] is not None else ""
    return f"""<p class="meta" style="margin:14px 0 0">Semana de {_dia_mes(r["inicio"])} a {_dia_mes(r["fim"])} · feita {_e(_quando(r["criado_em"]))}{seg}</p>
<div class="cartao porque" style="margin-top:12px"><h3>Resumo</h3><p>{_e(res["resumo"])}</p><p class="meta">{_e(res["limites"])}</p></div>
{f'<div class="numeros" style="margin-top:16px">{numeros}</div>' if numeros else ""}
{f'<div class="secao"><h2>Melhor e pior</h2><div class="grade-tendencias">{cartoes}</div></div>' if cartoes else ""}
<div class="secao"><h2>Pro próximo plano</h2><div class="cartao"><ol class="lista-numerada">{recs}</ol>
<p class="meta" style="margin:10px 0 0">O Diretor lê este relatório quando tu gera o próximo plano.</p></div></div>
<div class="secao"><h2>Os números</h2><div class="cartao tabela-rolavel"><table class="tabela"><thead><tr><th>Data</th><th>Formato</th>{cab}<th>Engaj.</th></tr></thead>
<tbody>{linhas}</tbody></table></div><p class="meta">Engajamento é curtidas, comentários, salvamentos e compartilhamentos divididos pelo alcance.
As linhas em destaque são da semana. Com * o post tem menos de dois dias e os números ainda mudam.</p></div>"""


@app.get("/analise", response_class=HTMLResponse)
def analise(id: int = 0):  # noqa: A002
    n = _negocio()
    if not n["id"]:
        return RedirectResponse("/negocio/editar?novo=1", status_code=303)
    todos = banco.relatorios(n["id"])
    atual = next((r for r in todos if r["id"] == id), todos[0] if todos else None)
    if not banco.conexao(n["id"]):
        acao = f'<div class="vazio">Liga o Instagram pra analisar. <a href="/instagram">Ligar</a></div>'
    else:
        acao = f'<div class="cartao">{_botao_analise(n, "Analisar a semana" if _falta_analise(todos[0] if todos else None) else "Analisar de novo")}</div>'
    corpo = _relatorio_html(atual) if atual else '<div class="vazio" style="margin-top:20px">Nenhuma análise ainda.</div>'
    outros = "".join((f'<span>{_dia_mes(r["inicio"])} a {_dia_mes(r["fim"])}</span>' if r["id"] == atual["id"] else
                      f'<a href="/analise?id={r["id"]}">{_dia_mes(r["inicio"])} a {_dia_mes(r["fim"])} · {_e(_quando(r["criado_em"]))}</a>')
                     for r in todos)
    historico = f'<div class="secao"><h2>Análises feitas</h2><div class="versoes">{outros}</div></div>' if len(todos) > 1 else ""
    return _pagina("Análise da semana", "negocio", f"""<a class="voltar" href="/negocio">{icone("voltar")}Meu negócio</a>
<div class="cabecalho"><div><h1>Análise da semana</h1><p>O Analista lê os números dos teus posts nos últimos 7 dias e compara com os anteriores.</p></div></div>
{acao}{corpo}{historico}""", alerta=False)


@app.post("/analise")
def analisar_agora(marca_id: str = Form(...), seguidores: str = Form("")):
    m = banco.marca(marca_id)
    if not m:
        raise HTTPException(404, "negócio não encontrado")
    banco.registrar(None, "Dono da empresa", "pediu a análise da semana", m["nome"])
    try:
        rel, dados, chamada, consultas = analista.analisar(m["diretrizes"])
    except RuntimeError as e:
        banco.registrar(None, analista.NOME, "não conseguiu analisar", str(e)[:200])
        return _erro("negocio", str(e), "/analise")
    seg = int(seguidores) if seguidores.strip().isdigit() else None
    rid = banco.salvar_relatorio(marca_id, seg, rel.model_dump(), dados)
    banco.registrar(None, analista.NOME, "fez o relatório da semana",
                    f'{len(dados["posts"])} posts lidos · {consultas} consultas pelo MCP',
                    chamada.modelo, chamada.tokens, chamada.duracao_s)
    return RedirectResponse(f"/analise?id={rid}", status_code=303)


# ---------- Instagram ----------
# Ligar a conta pelo login do Instagram (precisa do app da Meta no .env) ou colando o token gerado no painel da Meta.
# O token fica só no banco deste PC e nunca aparece na tela.

def _cartao_instagram(n: dict) -> str:
    con = banco.conexao(n["id"]) if n["id"] else None
    if con:
        foto = f'<img class="ig-foto" src="{_e(con["foto"])}" alt="">' if con.get("foto") else ""
        seg = f' · {con["seguidores"]} seguidores' if con.get("seguidores") is not None else ""
        return (f'<div class="cartao ig-cartao"><h3>{icone("instagram")}Instagram</h3><div class="ig-ligado">{foto}<div>'
                f'<b>@{_e(con["usuario"])}</b><p class="meta">Ligado{seg}. Os conteúdos aprovados saem sozinhos na hora marcada, '
                f'com o PC ligado.</p></div></div><a class="botao" href="/instagram">Ver a conexão</a></div>')
    ig = n["instagram"]
    texto = (f'<p><b>@{_e(ig)}</b> está cadastrado pelo nome. Os agentes usam pra conhecer o perfil, mas ainda não publicam.</p>'
             if ig else "<p>Teu Instagram ainda não está ligado.</p>")
    return (f'<div class="cartao ig-cartao"><h3>{icone("instagram")}Instagram</h3>{texto}'
            f'<a class="botao principal" href="/instagram">{icone("instagram")}Ligar pra publicar sozinho</a></div>')


@app.get("/instagram", response_class=HTMLResponse)
def tela_instagram(erro: str = ""):
    n = _negocio()
    if not n["id"]:
        return RedirectResponse("/negocio/editar?novo=1", status_code=303)
    con = banco.conexao(n["id"])
    aviso = f'<p class="erro-campo" role="alert">{_e(erro)}</p>' if erro else ""
    if con:
        validade = f'Vale até {_e(_dia_mes(con["expira_em"]))} e renova sozinho.' if con.get("expira_em") else ""
        corpo = f"""<a class="voltar" href="/negocio">{icone("voltar")}Meu negócio</a>
<div class="cabecalho"><div><h1>Instagram ligado</h1><p>Os conteúdos aprovados saem sozinhos na hora marcada, enquanto o PC estiver ligado.</p></div></div>
{aviso}<div class="cartao ig-ligado-grande">{f'<img class="ig-foto" src="{_e(con["foto"])}" alt="">' if con.get("foto") else ""}
<div><h2>@{_e(con["usuario"])}</h2><p class="meta">{_e(con.get("nome") or "")}{f' · {con["seguidores"]} seguidores' if con.get("seguidores") is not None else ""}</p>
<p class="meta">Ligado {_e(_quando(con["conectado_em"]))}. {validade}</p></div>
<form method="post" action="/instagram/desligar"><button class="botao">Desligar</button></form></div>"""
        return _pagina("Instagram", "negocio", corpo, alerta=False)
    entrar = (f'<a class="botao principal grande" href="/instagram/entrar">{icone("instagram")}Entrar com o Instagram</a>'
              if instagram.tem_app() else
              '<p class="meta">O login pelo Instagram precisa do ID e da chave do app da Meta no arquivo .env '
              '(IG_APP_ID e IG_APP_SECRET). Enquanto isso, dá pra ligar colando o token.</p>')
    pelo_buffer = (f"""<div class="cartao"><h3>Pelo Buffer</h3><p>O jeito mais simples: liga a conta do Instagram no Buffer
e o sistema publica por ele. Não precisa de app na Meta.</p><form method="post" action="/instagram/buffer" style="margin-top:14px">
<button class="botao principal grande">{icone("instagram")}Ligar pelo Buffer</button></form></div>""" if buffer.tem_chave() else "")
    corpo = f"""<a class="voltar" href="/negocio">{icone("voltar")}Meu negócio</a>
<div class="cabecalho"><div><h1>Ligar o Instagram</h1><p>Com a conta ligada, o sistema publica sozinho o que tu aprovar, na data e no horário do plano.</p></div></div>
{aviso}{pelo_buffer}<div class="duas-colunas">
<div class="cartao"><h3>O que precisa</h3><ol class="lista-numerada">
<li><b>Conta profissional.</b> No app do Instagram: Configurações, Tipo de conta e ferramentas, Mudar pra conta profissional (Empresa ou Criador de conteúdo).</li>
<li><b>App na Meta for Developers</b> com o caso de uso “Gerenciar mensagens e conteúdo no Instagram”.</li>
<li><b>A conta como testadora do app</b>, aceitando o convite no Instagram (Configurações, Apps e sites).</li></ol></div>
<div class="cartao"><h3>Ligar</h3>{entrar}
<form method="post" action="/instagram/token" class="campo" style="margin-top:18px"><label for="token">Ou cola o token gerado no painel da Meta</label>
<input type="password" id="token" name="token" autocomplete="off" required placeholder="Token de acesso">
<p class="ajuda">Painel do app, Configuração da API com login do Instagram, Gerar token. O token fica só neste PC.</p>
<button class="botao">{icone("check")}Ligar com o token</button></form></div></div>"""
    return _pagina("Instagram", "negocio", corpo, alerta=False)


def _ligar(marca_id: str, token: str) -> None:
    token, expira, perfil = instagram.preparar_token(token)
    tipo = (perfil.get("account_type") or "").upper()
    if tipo and tipo not in ("BUSINESS", "MEDIA_CREATOR"):
        raise instagram.ErroInstagram("A conta precisa ser profissional (Empresa ou Criador de conteúdo).")
    usuario = perfil.get("username") or ""
    banco.salvar_conexao(marca_id, str(perfil.get("user_id") or perfil.get("id")), usuario, perfil.get("name"),
                         perfil.get("profile_picture_url"), perfil.get("followers_count"), token, expira)
    m = banco.marca(marca_id)
    if m and usuario and not m["diretrizes"].get("instagram"):
        banco.salvar_marca(marca_id, {**m["diretrizes"], "instagram": usuario.lower()})
    banco.registrar(None, "Dono da empresa", "ligou o Instagram", f"@{usuario}")


@app.get("/instagram/entrar")
def instagram_entrar():
    n = _negocio()
    if not n["id"] or not instagram.tem_app():
        return RedirectResponse("/instagram", status_code=303)
    estado = secrets.token_urlsafe(16)
    banco.definir_preferencia("ig_estado", f'{estado}|{n["id"]}')
    return RedirectResponse(instagram.url_de_login(estado), status_code=303)


@app.get("/instagram/retorno")
def instagram_retorno(code: str = "", state: str = "", error: str = "", error_description: str = ""):
    guardado = (banco.preferencia("ig_estado") or "").split("|")
    if error or not code:
        return RedirectResponse(f"/instagram?erro={error_description or 'O login foi cancelado.'}", status_code=303)
    if len(guardado) != 2 or not secrets.compare_digest(guardado[0], state):
        return RedirectResponse("/instagram?erro=O login expirou. Tenta de novo.", status_code=303)
    banco.definir_preferencia("ig_estado", "")
    try:
        _ligar(guardado[1], instagram.trocar_codigo(code))
    except (instagram.ErroInstagram, KeyError) as e:
        return RedirectResponse(f"/instagram?erro={e}", status_code=303)
    return RedirectResponse("/negocio?ligado=1", status_code=303)


@app.post("/instagram/token")
def instagram_token(token: str = Form(...)):
    n = _negocio()
    if not n["id"]:
        raise HTTPException(400, "nenhum negócio aberto")
    try:
        _ligar(n["id"], token)
    except (instagram.ErroInstagram, KeyError) as e:
        return RedirectResponse(f"/instagram?erro={e}", status_code=303)
    return RedirectResponse("/negocio?ligado=1", status_code=303)


@app.post("/instagram/buffer")
def instagram_buffer():
    n = _negocio()
    if not n["id"]:
        raise HTTPException(400, "nenhum negócio aberto")
    esperado = (n["d"].get("instagram") or "").lower()
    try:
        canais = buffer.canais_instagram()
    except buffer.ErroBuffer as e:
        return RedirectResponse(f"/instagram?erro={e}", status_code=303)
    # Só liga a conta que está no cadastro do negócio, pra nunca publicar no perfil errado.
    canal = next((c for c in canais if c["usuario"].lower() == esperado), None) if esperado else None
    if not canal:
        motivo = (f"A conta @{esperado} não está ligada no Buffer." if esperado
                  else "Escreve o @ do Instagram em Meu negócio antes de ligar.")
        return RedirectResponse(f"/instagram?erro={motivo}", status_code=303)
    banco.salvar_conexao(n["id"], canal["id"], canal["usuario"], canal["nome"], canal["foto"], None, buffer.MARCADOR, None)
    banco.registrar(None, "Dono da empresa", "ligou o Instagram", f'@{canal["usuario"]} · pelo Buffer')
    return RedirectResponse("/negocio?ligado=1", status_code=303)


@app.post("/instagram/desligar")
def instagram_desligar():
    n = _negocio()
    if n["id"]:
        banco.apagar_conexao(n["id"])
        banco.registrar(None, "Dono da empresa", "desligou o Instagram")
    return RedirectResponse("/instagram", status_code=303)
