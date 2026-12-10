"""Agente Revisor: confere o texto e a arte pronta antes de o conteúdo chegar ao dono.

Recebe as imagens geradas (vê a arte de verdade, não só a descrição), segue a ordem da skill skills/revisor e devolve
"aprovado" ou "ajustar", com cada problema endereçado ao Copywriter ou ao Designer. Erro pequeno de português ele mesmo
corrige (correções diretas), e o código aplica a troca exata.
"""

import json
import re
from pathlib import Path

from .. import config, llm, skills
from ..modelos import Problema, Revisao

# Chavões que o código barra sozinho, sem depender do modelo (lista das regras de escrita do autor)
CHAVOES = ["confira", "descubra", "venha conferir", "imperdível", "imperdivel", "transforme", "transformar",
           "eleve", "elevar", "no mundo de hoje", "você sabia", "voce sabia", "toque especial", "experiência única",
           "experiencia unica", "surpreenda", "não perca", "nao perca", "o melhor da cidade", "sem igual"]

NOME = "Revisor"

SISTEMA = """Tu és o Revisor de uma pequena empresa e confere um conteúdo do Instagram antes de o dono ver.
Segue a ordem de conferência da skill abaixo. Recebe o conteúdo aprovado no plano, as diretrizes da marca, o texto do
Copywriter, as escolhas do Designer e a arte pronta (imagens anexadas).

- Antes de decidir, preenche fatos_sem_origem e frases_de_ia. Compara cada detalhe do texto com as diretrizes, o
  plano e a pesquisa: o que o negócio não disse (um sabor, uma decoração, um prazo, um número) é fato sem origem.
- "aprovado" quando nada precisa voltar. Erro pequeno de português vai em correcoes_diretas, com o trecho exato e a
  correção, e não impede a aprovação.
- "ajustar" quando algo precisa voltar: cada problema diz onde está, o que está errado, a correção exata e quem corrige
  (Copywriter ou Designer).
- Não reescreve o que está bom e não pede ajuste por gosto pessoal.
- Na arte, confere se o texto é o aprovado, se dá pra ler no celular e se o contraste é bom. Tamanho e margem quem
  garante é o modelo pronto; isso não volta pro Designer.
- A observação é uma frase pro dono (o que ele precisa saber antes de aprovar), ou vazia."""


# Limite de imagens por conteúdo: o carrossel do Instagram tem no máximo 10 lâminas
MAX_IMAGENS = 10


def _pedido(d: dict, formato: str, item: dict, texto: dict, design: dict, n_imagens: int = 0) -> str:
    return "\n\n".join([
        f"Formato: {formato}",
        f"Imagens anexadas: {n_imagens}, na ordem em que aparecem no post (lâmina 1, lâmina 2...). "
        "São todas as artes do conteúdo; não peça lâmina que já está anexada.",
        "Conteúdo aprovado no plano:\n" + json.dumps(item, ensure_ascii=False, indent=2),
        "Diretrizes da marca:\n" + json.dumps({k: v for k, v in d.items() if k not in ("logo", "id")},
                                              ensure_ascii=False, indent=2),
        "Texto do Copywriter:\n" + json.dumps(texto, ensure_ascii=False, indent=2),
        "Escolhas do Designer:\n" + json.dumps(design, ensure_ascii=False, indent=2),
    ])


def revisar(d: dict, formato: str, item: dict, texto: dict, design: dict, imagens: list[Path]):
    """Devolve (Revisao, llm.Chamada). `imagens` = todas as artes prontas (JPEG), até MAX_IMAGENS."""
    if config.MODO_TESTE:
        vazia = Revisao(fatos_sem_origem=[], frases_de_ia=[], resultado="aprovado", problemas=[],
                        correcoes_diretas=[], observacao="")
        return conferir(vazia, texto), llm.Chamada("modo de teste", None, 0.0)
    anexos = [(p.read_bytes(), "image/jpeg") for p in imagens[:MAX_IMAGENS] if p.exists()]
    rev, chamada = llm.gerar(skills.com_skill(SISTEMA, "revisor"),
                             _pedido(d, formato, item, texto, design, len(anexos)), Revisao,
                             0.2, imagens=anexos or None)
    return conferir(rev, texto), chamada


def _trechos(texto: dict) -> list[tuple[str, str]]:
    saida = [("legenda", texto.get("legenda", "")), ("título da arte", texto.get("titulo_arte", "")),
             ("apoio da arte", texto.get("apoio_arte", ""))]
    saida += [(f"lâmina {i}", f'{x["titulo"]} {x["texto"]}') for i, x in enumerate(texto.get("laminas") or [], 1)]
    saida += [(f"cena {i}", x["texto_na_tela"]) for i, x in enumerate(texto.get("cenas") or [], 1)]
    return saida


def conferir(rev: Revisao, texto: dict) -> Revisao:
    """Transforma o que o Revisor listou, mais os chavões achados pelo código, em problemas pro Copywriter."""
    for fato in rev.fatos_sem_origem:
        rev.problemas.append(Problema(onde="texto", o_que=f'"{fato}" não está nas diretrizes, no plano nem na pesquisa',
                                      correcao="Tirar ou trocar por algo que o negócio já disse", quem="Copywriter"))
    for frase in rev.frases_de_ia:
        rev.problemas.append(Problema(onde="texto", o_que=f'"{frase}" tem cara de texto de IA',
                                      correcao="Reescrever com uma frase simples e um fato concreto", quem="Copywriter"))
    for onde, trecho in _trechos(texto):
        for chavao in CHAVOES:
            if re.search(rf"\b{re.escape(chavao)}\b", trecho, re.IGNORECASE):
                rev.problemas.append(Problema(onde=onde, o_que=f'"{chavao}" é chavão de propaganda',
                                              correcao="Reescrever a frase sem essa expressão", quem="Copywriter"))
    rev.resultado = "ajustar" if rev.problemas else "aprovado"
    return rev


def aplicar_correcoes(texto: dict, rev: Revisao) -> tuple[dict, bool]:
    """Aplica as correções diretas onde o trecho aparece igual. Devolve (texto, se mudou algo que está na arte)."""
    na_arte = False

    def troca(s: str, antes: str, depois: str) -> str:
        return s.replace(antes, depois) if antes and antes in s else s

    for c in rev.correcoes_diretas:
        texto["legenda"] = troca(texto.get("legenda", ""), c.antes, c.depois)
        for campo in ("titulo_arte", "apoio_arte"):
            novo = troca(texto.get(campo, ""), c.antes, c.depois)
            na_arte |= novo != texto.get(campo, "")
            texto[campo] = novo
        for lam in texto.get("laminas") or []:
            for k in ("titulo", "texto"):
                novo = troca(lam[k], c.antes, c.depois)
                na_arte |= novo != lam[k]
                lam[k] = novo
        for cena in texto.get("cenas") or []:
            novo = troca(cena["texto_na_tela"], c.antes, c.depois)
            na_arte |= novo != cena["texto_na_tela"]
            cena["texto_na_tela"] = novo
    return texto, na_arte
