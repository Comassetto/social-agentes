"""Configuração lida do .env da raiz do sistema."""

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

DADOS = RAIZ / "dados"
BANCO = DADOS / "tc.db"  # dados da plataforma: marcas, planos, eventos
FLUXOS = DADOS / "fluxos.db"  # estado dos fluxos do LangGraph (checkpoints)
MARCAS = RAIZ / "marcas"

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODELO = os.getenv("GEMINI_MODELO", "gemini-3.6-flash").strip()
GEMINI_RESERVA = [m.strip() for m in os.getenv("GEMINI_MODELO_RESERVA", "gemini-3.5-flash-lite").split(",") if m.strip()]
GEMINI_TIMEOUT_S = float(os.getenv("GEMINI_TIMEOUT_S", "90"))
GEMINI_MAX_TOKENS = int(os.getenv("GEMINI_MAX_TOKENS", "16384"))  # plano de um mês passa de 8 mil

# YouTube Data API v3 (vídeos populares). Sem chave, a busca devolve exemplos marcados.
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()

# Sem chave, o sistema roda em modo de teste: os agentes devolvem respostas prontas e nada é enviado ao Gemini.
MODO_TESTE = os.getenv("MODO_TESTE", "").strip() == "1" or not GEMINI_API_KEY

PORTA = int(os.getenv("PORTA", "8040"))

# Instagram (API do Instagram com login do Instagram). O app é criado na Meta for Developers; o ID e a chave secreta
# ficam no .env. Sem eles, a conexão aceita um token gerado no painel da Meta (tela Meu negócio > Instagram).
IG_APP_ID = os.getenv("IG_APP_ID", "").strip()
IG_APP_SECRET = os.getenv("IG_APP_SECRET", "").strip()
IG_REDIRECT_URI = os.getenv("IG_REDIRECT_URI", f"http://localhost:{PORTA}/instagram/retorno").strip()
IG_API_VERSAO = os.getenv("IG_API_VERSAO", "v24.0").strip()

# Buffer: publica no Instagram sem app próprio na Meta. Chave de publish.buffer.com/settings/api.
BUFFER_API_KEY = os.getenv("BUFFER_API_KEY", "").strip()

# Link público das mídias: a API do Instagram baixa a imagem ou o vídeo de um endereço na internet. Sem URL_PUBLICA,
# o Publicador abre o túnel grátis do Cloudflare (cloudflared) só pra pasta dados/publicar.
URL_PUBLICA = os.getenv("URL_PUBLICA", "").strip().rstrip("/")
PORTA_MIDIAS = int(os.getenv("PORTA_MIDIAS", "8041"))
