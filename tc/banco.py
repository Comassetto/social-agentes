"""Banco de dados da plataforma (SQLite, um arquivo em dados/tc.db).

O estado dos fluxos do LangGraph fica à parte, em dados/fluxos.db, pra os dados da plataforma não se misturarem
com os do framework.
"""

import json
import sqlite3
import threading
from datetime import datetime

from . import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS marcas (
  id TEXT PRIMARY KEY,
  nome TEXT NOT NULL,
  diretrizes TEXT NOT NULL,
  atualizado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS planos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  marca_id TEXT NOT NULL REFERENCES marcas(id),
  thread_id TEXT NOT NULL,
  inicio TEXT NOT NULL,
  semanas INTEGER NOT NULL,
  pedido TEXT NOT NULL,
  pesquisa_id INTEGER REFERENCES pesquisas(id),
  versao INTEGER NOT NULL,
  conteudo TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'aguardando',
  feedback TEXT,
  criado_em TEXT NOT NULL,
  decidido_em TEXT
);
CREATE TABLE IF NOT EXISTS pesquisas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  marca_id TEXT NOT NULL REFERENCES marcas(id),
  thread_id TEXT,
  termos TEXT NOT NULL,
  resultado TEXT NOT NULL,
  brutos TEXT NOT NULL,
  criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS relatorios (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  marca_id TEXT NOT NULL REFERENCES marcas(id),
  inicio TEXT NOT NULL,
  fim TEXT NOT NULL,
  seguidores INTEGER,
  resultado TEXT NOT NULL,
  dados TEXT NOT NULL,
  criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS preferencias (
  chave TEXT PRIMARY KEY,
  valor TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conteudos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  plano_id INTEGER NOT NULL REFERENCES planos(id),
  marca_id TEXT NOT NULL REFERENCES marcas(id),
  semana INTEGER NOT NULL,
  ordem INTEGER NOT NULL,
  planejado TEXT NOT NULL,
  texto TEXT,
  design TEXT,
  revisao TEXT,
  arquivos TEXT,
  video_dono TEXT,
  versao INTEGER NOT NULL DEFAULT 0,
  voltas INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'na fila',
  feedback TEXT,
  erro TEXT,
  ig_media_id TEXT,
  link TEXT,
  criado_em TEXT NOT NULL,
  atualizado_em TEXT NOT NULL,
  publicado_em TEXT,
  UNIQUE (plano_id, ordem)
);
CREATE TABLE IF NOT EXISTS referencias (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  marca_id TEXT NOT NULL REFERENCES marcas(id),
  tipo TEXT NOT NULL,
  arquivo TEXT NOT NULL,
  descricao TEXT NOT NULL DEFAULT '',
  criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conexoes (
  marca_id TEXT PRIMARY KEY REFERENCES marcas(id),
  ig_user_id TEXT NOT NULL,
  usuario TEXT NOT NULL,
  nome TEXT,
  foto TEXT,
  seguidores INTEGER,
  token TEXT NOT NULL,
  expira_em TEXT,
  conectado_em TEXT NOT NULL,
  renovado_em TEXT
);
CREATE TABLE IF NOT EXISTS eventos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  thread_id TEXT,
  ator TEXT NOT NULL,
  acao TEXT NOT NULL,
  detalhe TEXT,
  modelo TEXT,
  tokens INTEGER,
  duracao_s REAL,
  criado_em TEXT NOT NULL
);
"""

_con: sqlite3.Connection | None = None
_trava = threading.Lock()


def _agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _db() -> sqlite3.Connection:
    global _con
    if _con is None:
        config.DADOS.mkdir(exist_ok=True)
        _con = sqlite3.connect(config.BANCO, check_same_thread=False)
        _con.row_factory = sqlite3.Row
    return _con


def _exec(sql: str, params=()) -> sqlite3.Cursor:
    with _trava:
        cur = _db().execute(sql, params)
        _db().commit()
        return cur


def iniciar() -> None:
    """Cria as tabelas e usa marcas/*.json como semente: a marca entra uma vez e depois é editada pelo app
    (tela Meu negócio). Pra recarregar do JSON, apagar a pasta dados/."""
    with _trava:
        _db().executescript(ESQUEMA)
    for arq in sorted(config.MARCAS.glob("*.json")):
        d = json.loads(arq.read_text(encoding="utf-8"))
        _exec("INSERT INTO marcas (id, nome, diretrizes, atualizado_em) VALUES (?, ?, ?, ?) ON CONFLICT(id) DO NOTHING",
              (d["id"], d["nome"], json.dumps(d, ensure_ascii=False), _agora()))


# ---------- marcas ----------

def marcas() -> list[dict]:
    return [dict(r) for r in _exec("SELECT id, nome FROM marcas ORDER BY nome")]


def marca(marca_id: str) -> dict | None:
    r = _exec("SELECT * FROM marcas WHERE id = ?", (marca_id,)).fetchone()
    if not r:
        return None
    return {"id": r["id"], "nome": r["nome"], "diretrizes": json.loads(r["diretrizes"])}


def salvar_marca(marca_id: str, diretrizes: dict) -> None:
    _exec("INSERT INTO marcas (id, nome, diretrizes, atualizado_em) VALUES (?, ?, ?, ?) "
          "ON CONFLICT(id) DO UPDATE SET nome=excluded.nome, diretrizes=excluded.diretrizes, atualizado_em=excluded.atualizado_em",
          (marca_id, diretrizes["nome"], json.dumps(diretrizes, ensure_ascii=False), _agora()))


def preferencia(chave: str) -> str | None:
    r = _exec("SELECT valor FROM preferencias WHERE chave = ?", (chave,)).fetchone()
    return r["valor"] if r else None


def definir_preferencia(chave: str, valor: str) -> None:
    _exec("INSERT INTO preferencias (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
          (chave, valor))


def marca_atual() -> dict | None:
    """O negócio aberto no app: o último escolhido em Meu negócio ou, se nenhum, o primeiro cadastrado."""
    escolhida = preferencia("negocio_atual")
    m = marca(escolhida) if escolhida else None
    if not m and (lista := marcas()):
        m = marca(lista[0]["id"])
    return m


# ---------- planos ----------

def _plano(r: sqlite3.Row) -> dict:
    p = dict(r)
    p["conteudo"], p["pedido"] = json.loads(p["conteudo"]), json.loads(p["pedido"])
    return p


def salvar_plano(marca_id: str, thread_id: str, inicio: str, semanas: int, pedido: dict, pesquisa_id: int | None,
                 versao: int, conteudo: dict) -> int:
    cur = _exec(
        "INSERT INTO planos (marca_id, thread_id, inicio, semanas, pedido, pesquisa_id, versao, conteudo, criado_em) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (marca_id, thread_id, inicio, semanas, json.dumps(pedido, ensure_ascii=False), pesquisa_id, versao,
         json.dumps(conteudo, ensure_ascii=False), _agora()),
    )
    return cur.lastrowid


def plano(plano_id: int) -> dict | None:
    r = _exec("SELECT * FROM planos WHERE id = ?", (plano_id,)).fetchone()
    return _plano(r) if r else None


def planos(marca_id: str, limite: int = 30) -> list[dict]:
    sql = "SELECT * FROM planos WHERE marca_id = ? ORDER BY id DESC LIMIT ?"
    return [_plano(r) for r in _exec(sql, (marca_id, limite))]


def planos_da_thread(thread_id: str) -> list[dict]:
    return [_plano(r) for r in _exec("SELECT * FROM planos WHERE thread_id = ? ORDER BY versao", (thread_id,))]


def decidir(plano_id: int, status: str, feedback: str | None) -> None:
    _exec("UPDATE planos SET status = ?, feedback = ?, decidido_em = ? WHERE id = ?",
          (status, feedback or None, _agora(), plano_id))


def historico(marca_id: str, limite: int = 20) -> list[dict]:
    """Conteúdos dos planos aprovados, do mais recente pro mais antigo. Vira 'publicações com métricas' depois."""
    itens = []
    for r in _exec("SELECT conteudo FROM planos WHERE marca_id = ? AND status = 'aprovado' ORDER BY inicio DESC",
                   (marca_id,)):
        for c in sorted(json.loads(r["conteudo"])["conteudos"], key=lambda c: c["data"], reverse=True):
            itens.append({"data": c["data"], "tipo": c["tipo"], "tema": c["tema"], "pilar": c["pilar"]})
    return itens[:limite]


# ---------- pesquisas ----------

def _pesquisa(r: sqlite3.Row) -> dict:
    p = dict(r)
    for k in ("termos", "resultado", "brutos"):
        p[k] = json.loads(p[k])
    return p


def salvar_pesquisa(marca_id: str, thread_id: str | None, termos: list, resultado: dict, brutos: dict) -> int:
    cur = _exec("INSERT INTO pesquisas (marca_id, thread_id, termos, resultado, brutos, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                (marca_id, thread_id, json.dumps(termos, ensure_ascii=False), json.dumps(resultado, ensure_ascii=False),
                 json.dumps(brutos, ensure_ascii=False), _agora()))
    return cur.lastrowid


def pesquisa(pesquisa_id: int) -> dict | None:
    r = _exec("SELECT * FROM pesquisas WHERE id = ?", (pesquisa_id,)).fetchone()
    return _pesquisa(r) if r else None


def ultima_pesquisa(marca_id: str) -> dict | None:
    r = _exec("SELECT * FROM pesquisas WHERE marca_id = ? ORDER BY id DESC LIMIT 1", (marca_id,)).fetchone()
    return _pesquisa(r) if r else None


# ---------- relatórios do Analista ----------

def _relatorio(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["resultado"], d["dados"] = json.loads(d["resultado"]), json.loads(d["dados"])
    return d


def salvar_relatorio(marca_id: str, seguidores: int | None, resultado: dict, dados: dict) -> int:
    return _exec("INSERT INTO relatorios (marca_id, inicio, fim, seguidores, resultado, dados, criado_em) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (marca_id, dados["inicio"], dados["fim"], seguidores, json.dumps(resultado, ensure_ascii=False),
                  json.dumps(dados, ensure_ascii=False), _agora())).lastrowid


def relatorio(relatorio_id: int) -> dict | None:
    r = _exec("SELECT * FROM relatorios WHERE id = ?", (relatorio_id,)).fetchone()
    return _relatorio(r) if r else None


def relatorios(marca_id: str, limite: int = 12) -> list[dict]:
    return [_relatorio(r) for r in _exec("SELECT * FROM relatorios WHERE marca_id = ? ORDER BY id DESC LIMIT ?",
                                         (marca_id, limite))]


# ---------- eventos (registro pra os indicadores) ----------

def registrar(thread_id: str | None, ator: str, acao: str, detalhe: str | None = None,
              modelo: str | None = None, tokens: int | None = None, duracao_s: float | None = None) -> None:
    _exec("INSERT INTO eventos (thread_id, ator, acao, detalhe, modelo, tokens, duracao_s, criado_em) "
          "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (thread_id, ator, acao, detalhe, modelo, tokens, duracao_s, _agora()))


def eventos_da_thread(thread_id: str) -> list[dict]:
    return [dict(r) for r in _exec("SELECT * FROM eventos WHERE thread_id = ? ORDER BY id", (thread_id,))]


# ---------- conteúdos produzidos (Copywriter, Designer e Revisor) ----------
# status: na fila -> produzindo -> aguardando (o dono vê) -> agendado (aprovado) -> publicando -> publicado.
# Também: atrasado (passou da hora com o PC desligado ou sem Instagram ligado) e erro.

JSON_CONTEUDO = ("planejado", "texto", "design", "revisao", "arquivos")


def _conteudo(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in JSON_CONTEUDO:
        d[k] = json.loads(d[k]) if d[k] else None
    d["arquivos"] = d["arquivos"] or []
    return d


def criar_conteudos(plano_id: int, marca_id: str, semana: int, itens: list[tuple[int, dict]]) -> list[int]:
    """Põe na fila os conteúdos de uma semana. `itens` = (ordem no plano, conteúdo planejado). Ignora os que já existem."""
    agora = _agora()
    for ordem, item in itens:
        _exec("INSERT INTO conteudos (plano_id, marca_id, semana, ordem, planejado, criado_em, atualizado_em) "
              "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(plano_id, ordem) DO NOTHING",
              (plano_id, marca_id, semana, ordem, json.dumps(item, ensure_ascii=False), agora, agora))
    return [r["id"] for r in _exec("SELECT id FROM conteudos WHERE plano_id = ? AND semana = ? ORDER BY ordem",
                                   (plano_id, semana))]


def conteudo(conteudo_id: int) -> dict | None:
    r = _exec("SELECT * FROM conteudos WHERE id = ?", (conteudo_id,)).fetchone()
    return _conteudo(r) if r else None


def conteudos_do_plano(plano_id: int) -> list[dict]:
    return [_conteudo(r) for r in _exec("SELECT * FROM conteudos WHERE plano_id = ? ORDER BY ordem", (plano_id,))]


def conteudos_da_marca(marca_id: str, status: tuple[str, ...] | None = None) -> list[dict]:
    sql, params = "SELECT * FROM conteudos WHERE marca_id = ?", [marca_id]
    if status:
        sql += f" AND status IN ({','.join('?' * len(status))})"
        params += list(status)
    return [_conteudo(r) for r in _exec(sql, params)]


def conteudos_com_status(*status: str) -> list[dict]:
    return [_conteudo(r) for r in _exec(f"SELECT * FROM conteudos WHERE status IN ({','.join('?' * len(status))}) "
                                        "ORDER BY id", status)]


def atualizar_conteudo(conteudo_id: int, **campos) -> None:
    sets, params = [], []
    for k, v in campos.items():
        sets.append(f"{k} = ?")
        params.append(json.dumps(v, ensure_ascii=False) if k in JSON_CONTEUDO and v is not None else v)
    sets.append("atualizado_em = ?")
    params += [_agora(), conteudo_id]
    _exec(f"UPDATE conteudos SET {', '.join(sets)} WHERE id = ?", params)


def designs_recentes(marca_id: str, limite: int = 4) -> list[dict]:
    """Os últimos designs da marca, pro Designer variar a composição."""
    rs = _exec("SELECT design FROM conteudos WHERE marca_id = ? AND design IS NOT NULL ORDER BY atualizado_em DESC LIMIT ?",
               (marca_id, limite))
    return [json.loads(r["design"]) for r in rs]


# ---------- referências (fotos do negócio e posts que o dono gosta) ----------

def referencias(marca_id: str, tipo: str | None = None) -> list[dict]:
    sql, params = "SELECT * FROM referencias WHERE marca_id = ?", [marca_id]
    if tipo:
        sql += " AND tipo = ?"
        params.append(tipo)
    return [dict(r) for r in _exec(sql + " ORDER BY id DESC", params)]


def referencia(ref_id: int) -> dict | None:
    r = _exec("SELECT * FROM referencias WHERE id = ?", (ref_id,)).fetchone()
    return dict(r) if r else None


def salvar_referencia(marca_id: str, tipo: str, arquivo: str, descricao: str) -> int:
    return _exec("INSERT INTO referencias (marca_id, tipo, arquivo, descricao, criado_em) VALUES (?, ?, ?, ?, ?)",
                 (marca_id, tipo, arquivo, descricao, _agora())).lastrowid


def apagar_referencia(ref_id: int) -> None:
    _exec("DELETE FROM referencias WHERE id = ?", (ref_id,))


# ---------- conexão com o Instagram (o token fica só neste PC) ----------

def conexao(marca_id: str) -> dict | None:
    r = _exec("SELECT * FROM conexoes WHERE marca_id = ?", (marca_id,)).fetchone()
    return dict(r) if r else None


def conexoes() -> list[dict]:
    return [dict(r) for r in _exec("SELECT * FROM conexoes")]


def salvar_conexao(marca_id: str, ig_user_id: str, usuario: str, nome: str | None, foto: str | None,
                   seguidores: int | None, token: str, expira_em: str | None) -> None:
    agora = _agora()
    _exec("INSERT INTO conexoes (marca_id, ig_user_id, usuario, nome, foto, seguidores, token, expira_em, conectado_em, "
          "renovado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(marca_id) DO UPDATE SET "
          "ig_user_id=excluded.ig_user_id, usuario=excluded.usuario, nome=excluded.nome, foto=excluded.foto, "
          "seguidores=excluded.seguidores, token=excluded.token, expira_em=excluded.expira_em, renovado_em=excluded.renovado_em",
          (marca_id, ig_user_id, usuario, nome, foto, seguidores, token, expira_em, agora, agora))


def renovar_conexao(marca_id: str, token: str, expira_em: str | None) -> None:
    _exec("UPDATE conexoes SET token = ?, expira_em = ?, renovado_em = ? WHERE marca_id = ?",
          (token, expira_em, _agora(), marca_id))


def apagar_conexao(marca_id: str) -> None:
    _exec("DELETE FROM conexoes WHERE marca_id = ?", (marca_id,))
