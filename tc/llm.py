"""Cliente do Gemini (SDK google-genai) com saída estruturada.

Se o modelo principal falha (por exemplo "503 UNAVAILABLE, high demand"), tenta os reservas.
Cada chamada tem tempo máximo, porque sem ele uma chamada a um modelo sobrecarregado pode ficar minutos parada.
"""

import asyncio
import time
from dataclasses import dataclass

from google import genai
from google.genai import types

from . import config

_cliente = None


def _gemini() -> genai.Client:
    global _cliente
    if _cliente is None:
        _cliente = genai.Client(
            api_key=config.GEMINI_API_KEY,
            http_options=types.HttpOptions(timeout=int(config.GEMINI_TIMEOUT_S * 1000)),
        )
    return _cliente


@dataclass
class Chamada:
    """O que fica registrado de cada chamada, pros indicadores do capítulo de resultados."""
    modelo: str
    tokens: int | None
    duracao_s: float


def gerar(sistema: str, pedido: str, esquema, temperatura: float = 0.7, imagens: list[tuple[bytes, str]] | None = None):
    """Devolve (objeto no formato `esquema`, Chamada). Levanta RuntimeError se nenhum modelo respondeu.
    `imagens` = [(bytes, tipo)], mandadas junto com o pedido (o Revisor vê a arte; o Designer vê o post de referência)."""
    contents = [*(types.Part.from_bytes(data=b, mime_type=m) for b, m in imagens), pedido] if imagens else pedido
    erros = []
    for modelo in [config.GEMINI_MODELO, *config.GEMINI_RESERVA]:
        for _ in range(2):
            inicio = time.monotonic()
            try:
                r = _gemini().models.generate_content(
                    model=modelo,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=sistema,
                        temperature=temperatura,
                        max_output_tokens=config.GEMINI_MAX_TOKENS,
                        response_mime_type="application/json",
                        response_schema=esquema,
                    ),
                )
                obj = r.parsed if isinstance(r.parsed, esquema) else esquema.model_validate_json(r.text or "")
                tokens = r.usage_metadata.total_token_count if r.usage_metadata else None
                return obj, Chamada(modelo, tokens, round(time.monotonic() - inicio, 1))
            except Exception as e:  # noqa: BLE001 — qualquer falha passa pro próximo modelo
                erros.append(f"{modelo}: {type(e).__name__}: {str(e)[:200]}")
                time.sleep(2)
    raise RuntimeError("O Gemini não respondeu. " + " | ".join(erros))


async def responder_async(contents: list, sistema: str, tools: list | None = None, temperatura: float = 0.4):
    """Uma rodada de conversa com ferramentas (chamada de função). Devolve (resposta bruta, Chamada).
    As ferramentas não são executadas aqui: quem chama lê `resposta.function_calls` e executa no servidor MCP."""
    erros = []
    for modelo in [config.GEMINI_MODELO, *config.GEMINI_RESERVA]:
        for _ in range(2):
            inicio = time.monotonic()
            try:
                r = await _gemini().aio.models.generate_content(
                    model=modelo,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=sistema,
                        temperature=temperatura,
                        max_output_tokens=config.GEMINI_MAX_TOKENS,
                        tools=tools,
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                    ),
                )
                tokens = r.usage_metadata.total_token_count if r.usage_metadata else None
                return r, Chamada(modelo, tokens, round(time.monotonic() - inicio, 1))
            except Exception as e:  # noqa: BLE001
                erros.append(f"{modelo}: {type(e).__name__}: {str(e)[:200]}")
                await asyncio.sleep(2)
    raise RuntimeError("O Gemini não respondeu. " + " | ".join(erros))
