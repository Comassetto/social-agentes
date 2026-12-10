"""Sobe a interface de aprovação: .venv\\Scripts\\python -m tc"""

import uvicorn

from . import config

modo = "modo de teste, sem Gemini" if config.MODO_TESTE else f"Gemini {config.GEMINI_MODELO}"
print(f"Interface em http://127.0.0.1:{config.PORTA} ({modo}). Ctrl+C pra parar.")
uvicorn.run("tc.web:app", host="127.0.0.1", port=config.PORTA, log_level="warning")
