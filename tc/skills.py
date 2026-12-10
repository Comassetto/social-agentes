"""Skills dos agentes, no padrão Agent Skills: uma pasta por agente em skills/<agente>/SKILL.md.

O texto da skill, sem o cabeçalho (nome e descrição), entra no fim das instruções de sistema do agente. A instrução
fixa do agente diz o que ele entrega e em que formato; a skill traz o método da função. A origem de cada skill está
em skills/FONTES.md.
"""

from functools import cache

from . import config

PASTA = config.RAIZ / "skills"


@cache
def carregar(agente: str) -> str:
    texto = (PASTA / agente / "SKILL.md").read_text(encoding="utf-8")
    if texto.startswith("---"):
        texto = texto.split("---", 2)[2]  # tira o cabeçalho
    return texto.strip()


def com_skill(sistema: str, agente: str) -> str:
    return f"{sistema}\n\nSegue também a skill abaixo, que traz o método da tua função.\n\n{carregar(agente)}"
