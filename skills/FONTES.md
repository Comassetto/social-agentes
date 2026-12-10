# Skills dos agentes: de onde veio cada uma

Cada agente que usa o modelo tem uma skill no padrão Agent Skills (uma pasta com `SKILL.md`). O texto, sem o
cabeçalho, entra no fim das instruções de sistema do agente (`tc/skills.py`). O Publicador não tem skill porque não
usa o modelo: as regras de publicação (formato, tamanho, limites da API) ficam no código.

As skills foram escritas em 23/11/2026 a partir de skills públicas achadas no skills.sh, traduzidas, resumidas e
adaptadas pra pequena empresa brasileira e pro que o sistema faz (só Instagram, API sem enquete nem link no story).
Nenhuma foi copiada inteira. As partes que dependiam de serviços pagos de terceiros (Publora, WoopSocial, Pixfaro)
foram tiradas.

| Skill | Agente | Baseada em | Licença |
|---|---|---|---|
| `diretor/` | Diretor de Marketing | social-media-skills/skills: content-calendar e content-pillars; jakeschincariol/instagram-agent-skill: ig-carousel (quando usar carrossel e quando usar Reels) | MIT |
| `pesquisa/` | Pesquisa | social-media-skills/skills: content-research-and-sourcing (método FACTS) | MIT |
| `copywriter/` | Copywriter | sergebulaev/instagram-skills: ig-caption-writer, ig-carousel-planner e ig-hashtag-strategist; jakeschincariol/instagram-agent-skill: ig-carousel; social-media-skills/skills: reels-script; coreyhaines31/marketingskills: copywriting e social | MIT |
| `designer/` | Designer | jakeschincariol/instagram-agent-skill: ig-carousel (1080 × 1350, HTML pra imagem, margens); social-media-skills/skills: quote-cards-and-text-graphics (legibilidade) | MIT |
| `revisor/` | Revisor | anthropics/knowledge-work-plugins: brand-voice-enforcement; social-media-skills/skills: content-research-and-sourcing; coreyhaines31/marketingskills: copy-editing | Apache-2.0 e MIT |
| `analista/` | Analista | social-media-skills/skills: analytics-and-reporting (método METER) | MIT |

As listas de "cara de texto de IA" e "cara de arte feita por IA" do Copywriter, do Designer e do Revisor vêm das
regras de escrita do autor, não das skills públicas.

Links: https://skills.sh e os repositórios no GitHub com os nomes acima.
