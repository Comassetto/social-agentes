"""Publicador e agendador. Não usam o modelo de linguagem: seguem regras fixas.

O agendador é uma rotina do sistema que acorda a cada 30 segundos, enquanto o servidor está ligado:
- renova o token do Instagram quando faltam menos de 10 dias pro fim;
- publica os conteúdos aprovados (status "agendado") quando chega a data e o horário do plano.

A API do Instagram não agenda post orgânico, então o horário é cuidado aqui e o PC precisa estar ligado. Se o horário
passou há mais de 12 horas (PC desligado ou Instagram não ligado), o conteúdo fica "atrasado" e espera o dono decidir,
porque publicar um post de dias atrás pode não fazer mais sentido. O dono também pode mandar publicar na hora.
"""

import threading
import traceback
from datetime import datetime, timedelta

from . import artes, banco, buffer, instagram, link_publico

ARQUIVOS = artes.ARQUIVOS
TOLERANCIA = timedelta(hours=12)
_trava = threading.Lock()
_parar = threading.Event()


def horario(c: dict) -> datetime:
    item = c["planejado"]
    return datetime.fromisoformat(f'{item["data"]}T{item.get("horario") or "12:00"}')


def legenda_completa(texto: dict) -> str:
    tags = " ".join(f"#{h}" for h in texto.get("hashtags") or [])
    return f'{texto.get("legenda", "").strip()}\n\n{tags}'.strip()[:2200]


def _registrar_publicado(c: dict, plano: dict, con: dict, media: str, link: str) -> None:
    banco.atualizar_conteudo(c["id"], status="publicado", ig_media_id=media, link=link, erro=None,
                             publicado_em=datetime.now().isoformat(timespec="seconds"))
    via = " · pelo Buffer" if con["token"] == buffer.MARCADOR else ""
    banco.registrar(plano["thread_id"], "Publicador", "publicou no Instagram",
                    f'{c["planejado"].get("tema", "")} · @{con["usuario"]}{via}')


def _ja_saiu_pelo_buffer(c: dict) -> bool:
    """Nova tentativa de um post que o Buffer já tinha aceitado: confere antes, pra não publicar repetido."""
    if not c.get("ig_media_id"):
        return False
    status = buffer.situacao(c["ig_media_id"])["status"]
    if status == "error":
        return False
    if status != "sent":
        buffer.esperar(c["ig_media_id"])
    return True


def publicar(conteudo_id: int) -> None:
    """Publica agora. Levanta erro se não der; o status fica "erro" com o motivo."""
    with _trava:
        c = banco.conteudo(conteudo_id)
        if not c or c["status"] not in ("agendado", "atrasado", "erro"):
            return
        con = banco.conexao(c["marca_id"])
        plano = banco.plano(c["plano_id"])
        if not con:
            raise RuntimeError("O Instagram deste negócio não está ligado (Meu negócio > Instagram).")
        if not c["arquivos"]:
            raise RuntimeError("O conteúdo não tem arte pronta.")
        banco.atualizar_conteudo(conteudo_id, status="publicando", erro=None)
        copias = []
        try:
            formato, ig, token = artes.formato_de(c["planejado"]), con["ig_user_id"], con["token"]
            legenda = legenda_completa(c["texto"] or {})
            if token == buffer.MARCADOR and _ja_saiu_pelo_buffer(c):
                _registrar_publicado(c, plano, con, c["ig_media_id"], buffer.situacao(c["ig_media_id"])["link"])
                return
            urls = []
            for rel in c["arquivos"]:
                url, copia = link_publico.disponibilizar(ARQUIVOS / rel)
                urls.append(url)
                copias.append(copia)
            if token == buffer.MARCADOR:
                media = buffer.criar(ig, formato, urls, legenda)
                banco.atualizar_conteudo(conteudo_id, ig_media_id=media)  # guardado antes de esperar, pra não repetir
                _registrar_publicado(c, plano, con, media, buffer.esperar(media))
                return
            if formato == "story":
                media = instagram.publicar_story(ig, token, urls[0])
            elif formato == "carrossel" and len(urls) > 1:
                media = instagram.publicar_carrossel(ig, token, urls, legenda)
            elif formato == "reels":
                media = instagram.publicar_reels(ig, token, urls[1], urls[0], legenda)
            else:
                media = instagram.publicar_imagem(ig, token, urls[0], legenda)
            _registrar_publicado(c, plano, con, media, instagram.link(media, token))
        except Exception as e:
            banco.atualizar_conteudo(conteudo_id, status="erro", erro=str(e)[:400])
            banco.registrar(plano["thread_id"], "Publicador", "não conseguiu publicar", str(e)[:200])
            raise
        finally:
            link_publico.retirar(copias)


def _renovar_tokens() -> None:
    limite = (datetime.now() + timedelta(days=10)).isoformat()
    for con in banco.conexoes():
        if con["expira_em"] and con["expira_em"] < limite:
            try:
                token, expira = instagram.renovar(con["token"])
                banco.renovar_conexao(con["marca_id"], token, expira)
            except instagram.ErroInstagram:
                traceback.print_exc()


def ciclo() -> None:
    _renovar_tokens()
    agora = datetime.now()
    for c in banco.conteudos_com_status("agendado"):
        quando = horario(c)
        if quando > agora:
            continue
        if agora - quando > TOLERANCIA:
            motivo = ("Passou da hora com o PC desligado." if banco.conexao(c["marca_id"])
                      else "Passou da hora e o Instagram não estava ligado.")
            banco.atualizar_conteudo(c["id"], status="atrasado", erro=motivo)
            continue
        if not banco.conexao(c["marca_id"]):
            continue  # espera ligar o Instagram, até a tolerância
        try:
            publicar(c["id"])
        except Exception:  # noqa: BLE001 — o erro já ficou no conteúdo; segue com os outros
            traceback.print_exc()


def _laco() -> None:
    while not _parar.wait(30):
        try:
            ciclo()
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def iniciar() -> None:
    threading.Thread(target=_laco, name="agendador", daemon=True).start()
