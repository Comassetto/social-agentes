"""Artes dos conteúdos: modelos em HTML no tamanho do Instagram e a conversão em JPEG (e em vídeo, no Reels).

O Designer escolhe o modelo, a fonte, a cor do fundo, a foto e a palavra em destaque (tc/agentes/designer.py). Este
arquivo monta o HTML de cada arte e usa o Chrome instalado, sem janela, pra tirar a foto da página. O ffmpeg converte
em JPEG, que é o formato de imagem aceito pela API do Instagram, e monta o vídeo do Reels com as cenas quando o dono não
mandou um vídeo. Tudo roda no PC, sem custo.
"""

import os
import re
import shutil
import struct
import subprocess
import tempfile
from html import escape
from pathlib import Path

from . import config

ARQUIVOS = config.DADOS / "arquivos"
FEED, VERTICAL = (1080, 1350), (1080, 1920)

# nome: (fonte do título, fonte do texto, peso do título, trecho da URL do Google Fonts)
FONTES = {
    "moderna": ("Plus Jakarta Sans", "Plus Jakarta Sans", 800, "family=Plus+Jakarta+Sans:wght@500;800"),
    "classica": ("Fraunces", "Source Sans 3", 700, "family=Fraunces:opsz,wght@9..144,700&family=Source+Sans+3:wght@500"),
    "forte": ("Archivo", "Archivo", 900, "family=Archivo:wght@500;900"),
}

# formato: {modelo: (descrição pro Designer, precisa de foto)}
MODELOS = {
    "imagem única": {
        "titulo-grande": ("Fundo de cor cheia, título grande no alto e a linha de apoio embaixo. Sem foto.", False),
        "foto-com-faixa": ("Foto ocupando a arte e uma faixa de cor embaixo com o título.", True),
        "foto-dividida": ("Foto na parte de cima e um bloco de cor embaixo com o título e o apoio.", True),
        "frase": ("Fundo liso com uma frase grande no centro. Serve pra afirmação, aviso ou dica curta.", False),
        "produto": ("Fundo liso, a foto do produto em destaque no meio e o título embaixo.", True),
    },
    "carrossel": {
        "carrossel-cor": ("Capa de cor cheia com o título grande; as outras lâminas em fundo liso.", False),
        "carrossel-foto": ("Capa com foto e faixa de cor com o título; as outras lâminas em fundo liso.", True),
    },
    "story": {
        "story-cor": ("Fundo de cor cheia com o texto grande no meio.", False),
        "story-foto": ("Foto na tela toda e o texto numa faixa de cor no meio.", True),
    },
    "reels": {
        "reels-cor": ("Capa e cenas com fundo de cor e o texto da tela no meio.", False),
        "reels-foto": ("Capa e cenas com as fotos do negócio e o texto da tela numa faixa.", True),
    },
}
SEM_FOTO = {"foto-com-faixa": "titulo-grande", "foto-dividida": "titulo-grande", "produto": "frase",
            "carrossel-foto": "carrossel-cor", "story-foto": "story-cor", "reels-foto": "reels-cor"}


def formato_de(item: dict) -> str:
    """Normaliza o formato que veio do plano: imagem única, carrossel, story ou reels."""
    if item.get("tipo") == "story":
        return "story"
    f = (item.get("formato") or "").lower()
    return "carrossel" if "carross" in f else "reels" if "reel" in f else "imagem única"


# ---------- cores ----------

def _lum(h: str) -> float:
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contraste(a: str, b: str) -> float:
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _melhor(fundo: str, opcoes: list[str], minimo: float = 4.5) -> str:
    for o in opcoes:
        if contraste(fundo, o) >= minimo:
            return o
    return max(("#ffffff", "#111111"), key=lambda o: contraste(fundo, o))


def paleta(d: dict) -> dict:
    """As três cores do Meu negócio: principal, neutra (a mais clara) e escura."""
    hexes = [m.group(0).lower() for c in d.get("cores", []) if (m := re.search(r"#[0-9a-fA-F]{6}", c))]
    principal = hexes[0] if hexes else "#4338ca"
    neutro = hexes[1] if len(hexes) > 1 else "#f5f3ef"
    escuro = hexes[2] if len(hexes) > 2 else "#1c1917"
    if _lum(neutro) < _lum(escuro):
        neutro, escuro = escuro, neutro
    return {"principal": principal, "neutro": neutro, "escuro": escuro}


def cores(p: dict, fundo: str) -> dict:
    """Fundo, texto (contraste 4,5:1) e destaque (3:1, porque vai só em título grande)."""
    bg = p.get(fundo) or p["principal"]
    texto = _melhor(bg, [p["escuro"], p["neutro"]] if fundo == "principal" else
                    [p["escuro"]] if fundo == "neutro" else [p["neutro"]])
    destaque = next((c for c in (p["principal"], p["neutro"], p["escuro"])
                     if c != bg and c != texto and contraste(bg, c) >= 3), None)
    return {"bg": bg, "texto": texto, "destaque": destaque, "suave": texto + "cc"}


# ---------- montagem do HTML ----------

def _tam(texto: str, maximo: int, minimo: int = 64) -> int:
    n = len(texto or "")
    fator = 1 if n <= 18 else .86 if n <= 32 else .74 if n <= 50 else .64 if n <= 80 else .56
    return max(minimo, round(maximo * fator))


def _titulo(texto: str, destaque: str, c: dict) -> str:
    t = escape(texto or "")
    d = escape(destaque or "").strip()
    if d and d in t:
        estilo = (f"color:{c['destaque']}" if c["destaque"] else
                  "text-decoration:underline;text-decoration-thickness:.08em;text-underline-offset:.12em")
        t = t.replace(d, f'<span style="{estilo}">{d}</span>', 1)
    return t


def _linhas(texto: str) -> str:
    return "<br>".join(escape(x.strip()) for x in (texto or "").splitlines() if x.strip())


def _pagina(w: int, h: int, fonte: str, bg: str, corpo: str, css: str = "") -> str:
    tit, txt, peso, query = FONTES.get(fonte, FONTES["moderna"])
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?{query}&display=block" rel="stylesheet">
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{width:{w}px;height:{h}px;overflow:hidden}}
body{{background:{bg};font-family:'{txt}',system-ui,sans-serif;position:relative;-webkit-font-smoothing:antialiased}}
.t{{font-family:'{tit}',system-ui,sans-serif;font-weight:{peso};line-height:1.06;letter-spacing:-.015em;text-wrap:balance}}
.a{{font-weight:500;line-height:1.32;text-wrap:pretty}}
.foto{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}}
.marca{{position:absolute;display:flex;align-items:center;gap:16px;font-weight:500;font-size:30px}}
.marca img{{height:60px;width:auto;max-width:220px;object-fit:contain}}
{css}
</style></head><body>{corpo}</body></html>"""


def _marca(d: dict, logo_url: str, cor: str, onde: str) -> str:
    usuario = d.get("instagram") or ""
    conteudo = (f'<img src="{escape(logo_url)}" alt="">' if logo_url else "") + (f"<span>@{escape(usuario)}</span>" if usuario else "")
    if not conteudo:
        conteudo = f"<span>{escape(d.get('nome', ''))}</span>"
    return f'<div class="marca" style="{onde};color:{cor}">{conteudo}</div>'


def _feed(modelo: str, d: dict, p: dict, design: dict, titulo: str, apoio: str, foto: str, logo: str) -> str:
    w, h = FEED
    fonte, destaque = design.get("fonte", "moderna"), design.get("destaque", "")
    c = cores(p, design.get("fundo", "principal"))
    tam = _tam(titulo, 124)
    tit = f'<h1 class="t" style="font-size:{tam}px;color:{c["texto"]}">{_titulo(titulo, destaque, c)}</h1>'
    apo = f'<p class="a" style="font-size:42px;color:{c["texto"]};margin-top:36px;opacity:.88">{escape(apoio)}</p>' if apoio else ""
    if modelo == "foto-com-faixa":
        corpo = (f'<img class="foto" src="{escape(foto)}" alt="">'
                 f'<div style="position:absolute;left:0;right:0;bottom:0;background:{c["bg"]};padding:64px 120px 140px">'
                 f'{tit.replace(f"font-size:{tam}px", f"font-size:{_tam(titulo, 100)}px")}{apo}</div>'
                 + _marca(d, logo, c["texto"], "left:120px;bottom:56px"))
    elif modelo == "foto-dividida":
        corpo = (f'<img class="foto" src="{escape(foto)}" alt="" style="height:56%">'
                 f'<div style="position:absolute;left:0;right:0;bottom:0;top:56%;background:{c["bg"]};padding:64px 120px">'
                 f'{tit.replace(f"font-size:{tam}px", f"font-size:{_tam(titulo, 92)}px")}{apo}</div>'
                 + _marca(d, logo, c["texto"], "left:120px;bottom:56px"))
    elif modelo == "frase":
        corpo = (f'<div style="position:absolute;inset:120px;display:flex;flex-direction:column;justify-content:center;'
                 f'text-align:center;align-items:center">{tit}{apo}</div>'
                 + _marca(d, logo, c["texto"], "left:0;right:0;justify-content:center;bottom:64px"))
    elif modelo == "produto":
        corpo = (f'<img src="{escape(foto)}" alt="" style="position:absolute;left:150px;top:130px;width:780px;height:700px;'
                 f'object-fit:cover;border-radius:36px">'
                 f'<div style="position:absolute;left:120px;right:120px;top:880px;text-align:center">'
                 f'{tit.replace(f"font-size:{tam}px", f"font-size:{_tam(titulo, 88, 60)}px")}'
                 f'{apo.replace("margin-top:36px", "margin-top:18px").replace("font-size:42px", "font-size:36px")}</div>'
                 + _marca(d, logo, c["texto"], "left:0;right:0;justify-content:center;bottom:56px"))
    else:  # titulo-grande
        corpo = (f'<div style="position:absolute;left:120px;right:120px;top:190px">{tit}{apo}</div>'
                 + _marca(d, logo, c["texto"], "left:120px;bottom:96px"))
    return _pagina(w, h, fonte, c["bg"], corpo)


def _lamina_interna(d: dict, p: dict, design: dict, titulo: str, texto: str, n: int, total: int, logo: str) -> str:
    w, h = FEED
    c = cores(p, "neutro")
    cor_tit = c["destaque"] if c["destaque"] and contraste(c["bg"], c["destaque"]) >= 4.5 else c["texto"]
    linhas = [x.strip(" -•\t") for x in (texto or "").splitlines() if x.strip(" -•\t")]
    corpo_txt = ("<ul style='list-style:none;display:flex;flex-direction:column;gap:22px'>"
                 + "".join(f"<li>{escape(x)}</li>" for x in linhas) + "</ul>") if len(linhas) > 1 else escape(texto or "")
    corpo = (f'<div style="position:absolute;right:120px;top:84px;font-size:30px;font-weight:500;color:{c["texto"]};opacity:.75">{n}/{total}</div>'
             f'<div style="position:absolute;left:120px;right:120px;top:230px">'
             f'<h2 class="t" style="font-size:{_tam(titulo, 84, 60)}px;color:{cor_tit}">{escape(titulo)}</h2>'
             f'<div class="a" style="font-size:44px;color:{c["texto"]};margin-top:48px">{corpo_txt}</div></div>'
             + _marca(d, logo, c["texto"], "left:120px;bottom:80px"))
    return _pagina(w, h, design.get("fonte", "moderna"), c["bg"], corpo)


def _vertical(modelo_foto: bool, d: dict, p: dict, design: dict, titulo: str, apoio: str, foto: str, logo: str,
              embaixo: bool = False) -> str:
    """Story, capa de Reels e cena de Reels (1080 × 1920). Os 250 px de cima e os 340 de baixo ficam sem texto."""
    w, h = VERTICAL
    c = cores(p, design.get("fundo", "principal"))
    tit = (f'<h1 class="t" style="font-size:{_tam(titulo, 118)}px;color:{c["texto"]}">'
           f'{_titulo(titulo, design.get("destaque", ""), c)}</h1>')
    apo = f'<p class="a" style="font-size:44px;color:{c["texto"]};margin-top:34px;opacity:.9">{escape(apoio)}</p>' if apoio else ""
    if modelo_foto and foto:
        posicao = "bottom:440px" if embaixo else "top:50%;transform:translateY(-50%)"
        corpo = (f'<img class="foto" src="{escape(foto)}" alt="">'
                 f'<div style="position:absolute;left:72px;right:72px;{posicao};background:{c["bg"]}f2;border-radius:28px;'
                 f'padding:56px 64px;text-align:center">{tit}{apo}</div>')
    else:
        corpo = (f'<div style="position:absolute;left:110px;right:110px;top:250px;bottom:340px;display:flex;'
                 f'flex-direction:column;justify-content:center;text-align:center;align-items:center">{tit}{apo}</div>')
    corpo += _marca(d, logo, "#ffffff" if modelo_foto and foto else c["texto"],
                    "left:0;right:0;justify-content:center;bottom:360px" if not (modelo_foto and foto) else
                    "left:72px;top:150px;text-shadow:0 1px 8px rgba(0,0,0,.5)")
    return _pagina(w, h, design.get("fonte", "moderna"), c["bg"], corpo)


def montar(formato: str, d: dict, texto: dict, design: dict, url_foto, logo_url: str) -> list[tuple[str, tuple[int, int]]]:
    """Devolve as artes do conteúdo como (html, (largura, altura)). `url_foto(nome)` dá o endereço da foto."""
    p = paleta(d)
    modelo = design.get("modelo") or next(iter(MODELOS[formato]))
    if modelo not in MODELOS[formato]:
        modelo = next(iter(MODELOS[formato]))
    foto = url_foto(design.get("foto")) if design.get("foto") else ""
    if MODELOS[formato][modelo][1] and not foto:
        modelo = SEM_FOTO.get(modelo, modelo)
    titulo, apoio = texto.get("titulo_arte", ""), texto.get("apoio_arte", "")
    if formato == "imagem única":
        return [(_feed(modelo, d, p, design, titulo, apoio, foto, logo_url), FEED)]
    if formato == "carrossel":
        laminas = texto.get("laminas") or [{"titulo": titulo, "texto": apoio}]
        total = len(laminas)
        capa = "foto-com-faixa" if modelo == "carrossel-foto" and foto else "titulo-grande"
        artes = [(_feed(capa, d, p, design, laminas[0]["titulo"], laminas[0]["texto"], foto, logo_url), FEED)]
        for i, lam in enumerate(laminas[1:-1], 2):
            artes.append((_lamina_interna(d, p, design, lam["titulo"], lam["texto"], i, total, logo_url), FEED))
        if total > 1:
            fim = dict(design, fundo="principal", destaque="")
            artes.append((_feed("titulo-grande", d, p, fim, laminas[-1]["titulo"], laminas[-1]["texto"], "", logo_url), FEED))
        return artes
    if formato == "story":
        return [(_vertical(modelo == "story-foto", d, p, design, titulo, apoio, foto, logo_url), VERTICAL)]
    # reels: capa + uma arte por cena
    com_foto = modelo == "reels-foto"
    artes = [(_vertical(com_foto, d, p, design, titulo, apoio, foto, logo_url), VERTICAL)]
    fotos = design.get("fotos_das_cenas") or []
    for i, cena in enumerate(texto.get("cenas") or []):
        f = url_foto(fotos[i]) if i < len(fotos) and fotos[i] else foto
        artes.append((_vertical(com_foto, d, p, dict(design, destaque=""), cena.get("texto_na_tela", ""), "", f, logo_url,
                                embaixo=True), VERTICAL))
    return artes


def amostras(d: dict, url_foto, logo_url: str, foto: str = "") -> list[tuple[str, str, str, str, tuple[int, int]]]:
    """Uma amostra de cada modelo com as cores da marca, pra tela Referências: (formato, modelo, descrição, html, tamanho)."""
    texto = {"titulo_arte": "Pão saindo agora do forno", "apoio_arte": "Passa aqui antes das 8h",
             "laminas": [{"titulo": "3 jeitos de guardar pão", "texto": "Dura mais e não perde a casca"},
                         {"titulo": "Pano de algodão", "texto": "Segura a umidade sem amolecer"},
                         {"titulo": "Passa no balcão", "texto": "Separamos o teu"}],
             "cenas": []}
    saida, fundos, fontes = [], ["principal", "neutro", "escuro"], list(FONTES)
    for formato, modelos in MODELOS.items():
        for i, (nome, (descricao, precisa_foto)) in enumerate(modelos.items()):
            design = {"modelo": nome, "fonte": fontes[i % 3], "fundo": fundos[i % 3], "foto": foto if precisa_foto else "",
                      "destaque": "agora"}
            html, tamanho = montar(formato, d, texto, design, url_foto, logo_url)[0]
            saida.append((formato, nome, descricao + ("" if foto or not precisa_foto else " (sem foto cadastrada, aparece a versão de cor)"),
                          html, tamanho))
    return saida


# ---------- conversão (Chrome sem janela e ffmpeg) ----------

def _programa(nome: str, padrao: list[str]) -> str:
    achado = os.getenv(nome.upper()) or shutil.which(nome) or next((c for c in padrao if Path(c).exists()), None)
    if not achado:
        raise RuntimeError(f"Não achei o {nome} neste PC.")
    return achado


def chrome() -> str:
    return _programa("chrome", [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"])


def ffmpeg() -> str:
    return _programa("ffmpeg", [])


def _tamanho_png(caminho: Path) -> tuple[int, int]:
    with open(caminho, "rb") as f:
        cabecalho = f.read(24)
    return struct.unpack(">II", cabecalho[16:24])


def _fotografar(html: Path, saida_jpg: Path, w: int, h: int, perfil: str) -> None:
    png = saida_jpg.with_suffix(".png")
    subprocess.run([chrome(), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                    "--no-default-browser-check", f"--user-data-dir={perfil}", "--force-device-scale-factor=1",
                    f"--window-size={w},{h}", "--virtual-time-budget=8000", "--allow-file-access-from-files",
                    f"--screenshot={png}", html.as_uri()], capture_output=True, timeout=120)
    if not png.exists():
        raise RuntimeError("O Chrome não gerou a imagem da arte.")
    if _tamanho_png(png) != (w, h):
        raise RuntimeError(f"A arte saiu com {_tamanho_png(png)} em vez de {(w, h)}.")
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(png), "-q:v", "2", str(saida_jpg)],
                   capture_output=True, timeout=60, check=True)
    png.unlink(missing_ok=True)


def _video_das_cenas(cenas: list[tuple[Path, int]], saida: Path) -> None:
    lista = saida.with_suffix(".txt")
    linhas = [f"file '{c.as_posix()}'\nduration {max(2, min(8, int(s or 3)))}" for c, s in cenas]
    lista.write_text("\n".join(linhas) + f"\nfile '{cenas[-1][0].as_posix()}'\n", encoding="utf-8")
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lista),
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest", "-vf", "fps=30,format=yuv420p",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "128k",
                    "-movflags", "+faststart", str(saida)], capture_output=True, timeout=300, check=True)
    lista.unlink(missing_ok=True)


def _video_do_dono(origem: Path, saida: Path) -> None:
    """Deixa o vídeo do dono no padrão do Reels: 1080 × 1920, H.264, AAC, até 90 s."""
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(origem), "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-map", "0:v:0", "-map", "0:a:0?", "-map", "1:a", "-t", "90",
                    "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "128k", "-shortest",
                    "-movflags", "+faststart", str(saida)], capture_output=True, timeout=600, check=True)


def renderizar(conteudo_id: int, d: dict, formato: str, texto: dict, design: dict, versao: int,
               video_dono: str | None = None) -> list[str]:
    """Gera os arquivos do conteúdo em dados/arquivos/<marca>/producao/<id>/ e devolve os caminhos relativos a
    dados/arquivos. Reels: [capa.jpg, video.mp4]. Os outros: um JPEG por arte, em ordem."""
    marca = d["id"]
    pasta = ARQUIVOS / marca / "producao" / str(conteudo_id)
    if pasta.exists():
        shutil.rmtree(pasta)
    pasta.mkdir(parents=True)
    refs = ARQUIVOS / marca / "referencias"
    logo = (ARQUIVOS / marca / d["logo"]).as_uri() if d.get("logo") and (ARQUIVOS / marca / d["logo"]).exists() else ""

    def url_foto(nome: str) -> str:
        caminho = refs / Path(nome).name
        return caminho.as_uri() if nome and caminho.exists() else ""

    artes = montar(formato, d, texto, design, url_foto, logo)
    perfil = tempfile.mkdtemp(prefix="tc-chrome-")
    jpgs = []
    try:
        for i, (html, (w, h)) in enumerate(artes, 1):
            pagina = pasta / f"v{versao}-{i}.html"
            pagina.write_text(html, encoding="utf-8")
            jpg = pasta / f"v{versao}-{i}.jpg"
            _fotografar(pagina, jpg, w, h, perfil)
            pagina.unlink(missing_ok=True)
            jpgs.append(jpg)
    finally:
        shutil.rmtree(perfil, ignore_errors=True)
    if formato != "reels":
        return [j.relative_to(ARQUIVOS).as_posix() for j in jpgs]
    video = pasta / f"v{versao}.mp4"
    if video_dono and (ARQUIVOS / video_dono).exists():
        _video_do_dono(ARQUIVOS / video_dono, video)
    else:
        duracoes = [3] + [c.get("duracao_s", 3) for c in texto.get("cenas") or []]
        _video_das_cenas(list(zip(jpgs, duracoes)), video)
    for j in jpgs[1:]:
        j.unlink(missing_ok=True)
    return [jpgs[0].relative_to(ARQUIVOS).as_posix(), video.relative_to(ARQUIVOS).as_posix()]
