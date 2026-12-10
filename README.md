# Social Agentes

Plataforma multiagente que planeja, produz, revisa e agenda conteúdos para o Instagram de pequenas empresas.
O dono da empresa aprova o plano e cada conteúdo antes de qualquer publicação.

Desenvolvida no Trabalho de Conclusão de Curso "Automação de marketing em redes sociais para pequenas empresas por meio
de um sistema multiagente de inteligência artificial", de Bruno Comassetto, Engenharia de Computação, UNISC, 2026.
Orientador: Prof. Kurt Werner Molz.

## Agentes

São sete agentes. O Diretor de Marketing coordena o planejamento e os outros seis têm uma função cada.

| Agente | Função |
|---|---|
| Diretor de Marketing | Monta o plano do período (uma semana a um mês) a partir das diretrizes da marca, do pedido do dono e da pesquisa |
| Pesquisa | Busca vídeos populares, notícias e pesquisas relacionadas ao negócio, escolhendo as consultas pelo servidor MCP |
| Copywriter | Escreve a legenda, as hashtags, o texto da arte, as lâminas do carrossel e as cenas do Reels |
| Designer | Escolhe o modelo de arte, a fonte, o fundo, a foto e o destaque |
| Revisor | Confere o texto e todas as artes prontas e devolve ao Copywriter ou ao Designer o que precisa de ajuste |
| Publicador | Publica no horário os conteúdos aprovados, por regras fixas, sem modelo de linguagem |
| Analista | Lê as métricas dos posts e sugere mudanças para o próximo plano |

## Tecnologias

Python 3.13, LangGraph (fluxos e pontos de aprovação), Gemini pelo SDK google-genai, SQLite, FastAPI, MCP (servidor
próprio com as ferramentas da Pesquisa e do Analista), Chrome sem janela e ffmpeg para montar as artes, e Buffer para
publicar no Instagram.

## Como rodar

Precisa do Python 3.13, do Google Chrome e do ffmpeg no PATH.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python -m tc
```

Depois abrir http://127.0.0.1:8040. Com o `GEMINI_API_KEY` vazio, a plataforma roda em modo de teste: os agentes
devolvem respostas prontas e nenhuma chamada vai para o modelo. As outras chaves estão explicadas no `.env.example`.

## Onde fica cada coisa

| Caminho | Conteúdo |
|---|---|
| `tc/agentes/` | Um arquivo por agente: instruções, pedido e resposta do modo de teste |
| `tc/fluxos/` | Grafos do LangGraph: planejamento e produção |
| `skills/` | Skill de cada agente. A origem e a licença de cada uma estão em `skills/FONTES.md` |
| `tc/modelos.py` | Formato das respostas dos agentes (saída estruturada) |
| `tc/llm.py` | Cliente do Gemini, com modelos reserva e tempo máximo por chamada |
| `tc/banco.py` | Banco SQLite: marcas, planos, conteúdos, relatórios, referências e eventos |
| `tc/web.py` e `tc/static/` | Interface web |
| `tc/artes.py` | Modelos de arte em HTML e conversão em JPEG e vídeo |
| `tc/publicador.py` | Publicador e agendador |
| `tc/buffer.py` e `tc/instagram.py` | Conectores do Buffer e da API do Instagram |
| `tc/mcp_servidor.py` e `tc/fontes.py` | Servidor MCP e fontes de pesquisa (YouTube, Google Notícias, sugestões de busca) |
| `marcas/exemplo.json` | Marca fictícia de exemplo |

A tabela `eventos` registra cada chamada de agente (modelo, tokens e tempo) e cada decisão humana. Os números do
capítulo de resultados do trabalho saíram dela.

## Trabalhos futuros

Publicar de fato e medir a constância e o desempenho das publicações, avaliar a qualidade dos conteúdos com donos de
pequenos negócios, incluir o Facebook e hospedar a plataforma em servidor, para que o agendador não dependa de um
computador ligado.
