"""Link público das mídias.

A API do Instagram não recebe o arquivo: ela baixa a imagem ou o vídeo de um endereço na internet. Na hora de publicar,
o Publicador copia os arquivos pra dados/publicar/ com nomes aleatórios. Um servidor só de arquivos (porta 8041) serve
essa pasta e o túnel grátis do Cloudflare (cloudflared, sem conta) dá um endereço https pra ele. A interface do app não
fica exposta: só essa pasta, e cada arquivo sai de lá depois de publicado.

Se o .env tiver URL_PUBLICA (um endereço próprio que já aponta pra porta 8041), usa ela no lugar do túnel.
"""

import functools
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import config

PASTA = config.DADOS / "publicar"
_trava = threading.Lock()
_servidor: ThreadingHTTPServer | None = None
_tunel: subprocess.Popen | None = None
_url: str = ""


class _SoArquivos(SimpleHTTPRequestHandler):
    def list_directory(self, path):  # sem listagem da pasta
        self.send_error(404)

    def log_message(self, *args):  # sem uma linha por pedido no terminal
        pass


def cloudflared() -> str | None:
    candidatos = [os.getenv("CLOUDFLARED"), shutil.which("cloudflared"),
                  r"C:\Program Files (x86)\cloudflared\cloudflared.exe", r"C:\Program Files\cloudflared\cloudflared.exe",
                  str(Path.home() / "AppData/Local/Microsoft/WinGet/Links/cloudflared.exe")]
    return next((c for c in candidatos if c and Path(c).exists()), None)


def _subir_servidor() -> None:
    global _servidor
    if _servidor:
        return
    PASTA.mkdir(parents=True, exist_ok=True)
    (PASTA / "ok.txt").write_text("ok", encoding="utf-8")
    _servidor = ThreadingHTTPServer(("127.0.0.1", config.PORTA_MIDIAS),
                                    functools.partial(_SoArquivos, directory=str(PASTA)))
    threading.Thread(target=_servidor.serve_forever, name="midias", daemon=True).start()


def _abrir_tunel() -> str:
    global _tunel
    exe = cloudflared()
    if not exe:
        raise RuntimeError("Falta o link público pras mídias: instalar o cloudflared (túnel grátis do Cloudflare) "
                           "ou pôr URL_PUBLICA no .env.")
    _tunel = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{config.PORTA_MIDIAS}"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                              errors="replace")
    # Só devolve o endereço depois que o túnel registra a conexão: perguntar o DNS antes disso faz o Windows guardar
    # a resposta "não existe" por alguns minutos.
    fim, url = time.monotonic() + 60, ""
    while time.monotonic() < fim:
        linha = _tunel.stderr.readline()
        if m := re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", linha or ""):
            url = m.group(0)
        if url and "Registered tunnel connection" in (linha or ""):
            threading.Thread(target=lambda: [None for _ in _tunel.stderr], daemon=True).start()  # esvazia o log
            return url
        if _tunel.poll() is not None:
            break
    raise RuntimeError("O túnel do Cloudflare não abriu.")


def _responde(url: str, segundos: int = 90) -> bool:
    time.sleep(5)
    fim = time.monotonic() + segundos
    while time.monotonic() < fim:
        try:
            with urllib.request.urlopen(f"{url}/ok.txt", timeout=10) as r:
                if r.status == 200:
                    return True
        except OSError:
            time.sleep(3)
    return False


def endereco() -> str:
    """O endereço público da pasta de mídias, abrindo o servidor e o túnel na primeira vez."""
    global _url
    with _trava:
        _subir_servidor()
        if config.URL_PUBLICA:
            return config.URL_PUBLICA
        if _url and _tunel and _tunel.poll() is None:
            return _url
        _url = _abrir_tunel()
        if not _responde(_url):
            raise RuntimeError("O túnel abriu, mas o endereço público não respondeu.")
        return _url


def disponibilizar(origem: Path) -> tuple[str, Path]:
    """Copia o arquivo pra pasta pública com nome aleatório. Devolve (url, cópia)."""
    base = endereco()
    copia = PASTA / f"{secrets.token_urlsafe(16)}{origem.suffix.lower()}"
    shutil.copyfile(origem, copia)
    return f"{base}/{copia.name}", copia


def retirar(copias: list[Path]) -> None:
    for c in copias:
        c.unlink(missing_ok=True)
