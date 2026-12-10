"""Agente Designer: decide como fica a arte de um conteúdo.

Ele não desenha pixel por pixel: escolhe entre os modelos da biblioteca (tc/artes.py) o que combina com a ideia, a
fonte, qual cor da marca vai no fundo, a foto do negócio e a palavra em destaque. O sistema monta a arte com essas
escolhas e converte em JPEG. Segue a skill skills/designer. Só se baseia num post de referência quando o dono pede.
"""

import json
from pathlib import Path

from .. import artes, config, llm, skills
from ..modelos import Design

NOME = "Designer"

SISTEMA = """Tu és o Designer de uma pequena empresa e decide como fica a arte de um conteúdo do Instagram.
A arte é montada pelo sistema com modelos prontos, no tamanho certo e com as cores da marca. Tu escolhe:
- o modelo, só entre os permitidos pro formato (a lista vem no pedido, com o que cada um faz);
- a fonte: moderna, classica ou forte, combinando com o tom da marca;
- o fundo: principal, neutro ou escuro (as cores da marca);
- a foto, só entre as fotos do negócio listadas, copiando o nome do arquivo igual. Se nenhuma combina, deixa vazio e
  escolhe um modelo que não precisa de foto;
- no Reels, uma foto por cena (pode repetir ou deixar vazio);
- o destaque: uma palavra ou expressão curta copiada igual do título, ou vazio;
- o texto alternativo e, em uma frase, o porquê da escolha.

Varia a composição em relação às últimas artes da marca (a lista vem no pedido), sem perder a cara da marca.
Se vier um post de referência anexado, escolhe o modelo, a fonte e o fundo que mais se aproximam do estilo dele.
Se vier um pedido de ajuste, muda só o que foi pedido."""


def _pedido(d, formato, item, texto, fotos, recentes, anterior, ajuste, tem_referencia) -> str:
    modelos = "\n".join(f"- {nome}: {desc}{' Precisa de foto.' if foto else ''}"
                        for nome, (desc, foto) in artes.MODELOS[formato].items())
    partes = [
        f"Formato: {formato}",
        "Modelos permitidos:\n" + modelos,
        "Conteúdo aprovado no plano:\n" + json.dumps(item, ensure_ascii=False, indent=2),
        "Texto do Copywriter:\n" + json.dumps(texto, ensure_ascii=False, indent=2),
        "Marca: " + json.dumps({k: d.get(k) for k in ("nome", "segmento", "tom_de_voz", "cores", "restricoes")},
                               ensure_ascii=False),
        "Fotos do negócio:\n" + ("\n".join(f"- {f['arquivo']}: {f['descricao'] or 'sem descrição'}" for f in fotos)
                                 if fotos else "nenhuma"),
        "Últimas artes da marca: " + (json.dumps([{k: r.get(k) for k in ("modelo", "fonte", "fundo")} for r in recentes],
                                                 ensure_ascii=False) if recentes else "nenhuma"),
    ]
    if tem_referencia:
        partes.append("O dono anexou um post de referência e quer uma arte no estilo dele.")
    if anterior and ajuste:
        partes.append("Arte anterior:\n" + json.dumps(anterior, ensure_ascii=False))
        partes.append(f"Ajuste pedido: {ajuste}")
    return "\n\n".join(partes)


def _conferir(dz: Design, formato: str, texto: dict, fotos: list[dict], n_cenas: int) -> Design:
    """Garante que as escolhas existem: modelo do formato, foto cadastrada, fonte e fundo válidos."""
    nomes = {f["arquivo"] for f in fotos}
    if dz.modelo not in artes.MODELOS[formato]:
        dz.modelo = next(iter(artes.MODELOS[formato]))
    dz.foto = dz.foto if dz.foto in nomes else ""
    dz.fotos_das_cenas = [(f if f in nomes else "") for f in dz.fotos_das_cenas][:n_cenas]
    dz.fonte = dz.fonte if dz.fonte in artes.FONTES else "moderna"
    dz.fundo = dz.fundo if dz.fundo in ("principal", "neutro", "escuro") else "principal"
    titulo = texto.get("titulo_arte") or ""
    dz.destaque = dz.destaque if dz.destaque and dz.destaque in titulo else ""
    return dz


def _design_de_teste(formato: str, texto: dict, fotos: list[dict], recentes: list[dict]) -> Design:
    ultimo = recentes[0] if recentes else {}
    opcoes = [m for m, (_, foto) in artes.MODELOS[formato].items() if fotos or not foto]
    modelo = next((m for m in opcoes if m != ultimo.get("modelo")), opcoes[0])
    fundo = "neutro" if ultimo.get("fundo") == "principal" else "principal"
    palavras = (texto.get("titulo_arte") or "").split()
    return Design(modelo=modelo, fonte="moderna", fundo=fundo, foto=fotos[0]["arquivo"] if fotos else "",
                  fotos_das_cenas=[f["arquivo"] for f in fotos[:len(texto.get("cenas") or [])]],
                  destaque=palavras[-1] if palavras else "", alt=f'Arte com o texto "{texto.get("titulo_arte", "")}"',
                  por_que="Modo de teste: varia o modelo e o fundo em relação à última arte.")


def desenhar(d: dict, formato: str, item: dict, texto: dict, fotos: list[dict], recentes: list[dict],
             anterior: dict | None = None, ajuste: str | None = None, referencia: Path | None = None):
    """Devolve (Design, llm.Chamada). `referencia` = imagem do post que o dono quer como estilo."""
    n_cenas = len(texto.get("cenas") or [])
    if config.MODO_TESTE:
        return _conferir(_design_de_teste(formato, texto, fotos, recentes), formato, texto, fotos, n_cenas), \
            llm.Chamada("modo de teste", None, 0.0)
    imagens = None
    if referencia and referencia.exists():
        tipo = "image/png" if referencia.suffix.lower() == ".png" else "image/webp" if referencia.suffix.lower() == ".webp" \
            else "image/jpeg"
        imagens = [(referencia.read_bytes(), tipo)]
    dz, chamada = llm.gerar(skills.com_skill(SISTEMA, "designer"),
                            _pedido(d, formato, item, texto, fotos, recentes, anterior, ajuste, bool(imagens)),
                            Design, 0.6, imagens=imagens)
    return _conferir(dz, formato, texto, fotos, n_cenas), chamada
