"""Formatos das respostas dos agentes. O Gemini devolve JSON nesses formatos (saída estruturada)."""

from pydantic import BaseModel, Field


# ---------- Pesquisa ----------

class Tendencia(BaseModel):
    tema: str = Field(description="O assunto em alta, em poucas palavras")
    por_que: str = Field(description="O que nos resultados mostra que ele está em alta, em uma frase")
    como_usar: str = Field(description="Como a marca pode aproveitar num post ou story, em uma frase")


class Alerta(BaseModel):
    titulo: str = Field(description="Título da notícia, como veio na fonte")
    link: str = Field(description="Link da notícia, copiado dos resultados")
    urgencia: str = Field(description="alta (comentar em até 2 dias) ou média (na semana)")
    por_que_comentar: str = Field(description="Por que a notícia importa pro negócio ou pro público, em uma frase")
    sugestao: str = Field(description="Como comentar: formato e ângulo, em uma frase")


class ResultadoPesquisa(BaseModel):
    resumo: str = Field(description="O que a pesquisa achou, em até três frases")
    tendencias: list[Tendencia]
    alertas: list[Alerta] = Field(description="Só notícia que a marca precisa comentar. Vazia se não houver")


# ---------- Diretor ----------

class ConteudoPlanejado(BaseModel):
    data: str = Field(description="Data no formato AAAA-MM-DD, dentro do período")
    horario: str = Field(description="Horário no formato HH:MM")
    tipo: str = Field(description="post ou story")
    formato: str = Field(description="Post: imagem única, carrossel ou reels. Story: story")
    pilar: str = Field(description="Pilar de conteúdo da marca")
    objetivo: str = Field(description="alcance, engajamento, conversão ou relacionamento")
    origem: str = Field(description="ideia do dono, tendência, notícia ou diretrizes")
    tema: str = Field(description="Tema em poucas palavras")
    ideia: str = Field(description="O que o conteúdo mostra ou diz, em uma ou duas frases")
    chamada: str = Field(description="A ação que o conteúdo pede ao público")


class PlanoDeConteudo(BaseModel):
    foco: str = Field(description="O foco do período em uma frase")
    conteudos: list[ConteudoPlanejado]
    justificativa: str = Field(description="Por que esse plano e essa quantidade de posts e stories, em até três frases")


# ---------- Analista ----------

class RelatorioSemanal(BaseModel):
    resumo: str = Field(description="O resultado da semana em duas ou três frases, com os números que vieram")
    por_que_melhor: str = Field(description="O que os números do melhor post mostram, em uma frase, ou vazio")
    por_que_pior: str = Field(description="O que os números do pior post mostram, em uma frase, ou vazio")
    limites: str = Field(description="O que ainda não dá pra concluir e os números que faltaram, em até duas frases")
    recomendacoes: list[str] = Field(description="Três recomendações concretas pro próximo plano, uma frase cada")


# ---------- Produção: Copywriter ----------

class Lamina(BaseModel):
    titulo: str = Field(description="Título da lâmina, de 3 a 7 palavras (na capa, até 6)")
    texto: str = Field(description="Texto embaixo do título, até 25 palavras. Pode ter quebras de linha pra lista")


class Cena(BaseModel):
    o_que_mostrar: str = Field(description="O que aparece na cena: o que filmar ou qual foto do negócio usar")
    texto_na_tela: str = Field(description="Texto escrito na tela nessa cena, curto")
    duracao_s: int = Field(description="Duração da cena em segundos, de 2 a 8")


class TextoDoConteudo(BaseModel):
    legenda: str = Field(description="Legenda completa (post e Reels). Vazia no story, que não tem legenda")
    hashtags: list[str] = Field(description="De 3 a 5 hashtags sem o #. Vazia no story")
    titulo_arte: str = Field(description="Imagem única: título da arte. Story: texto da tela. Reels: frase da capa. "
                                         "Carrossel: o mesmo título da capa")
    apoio_arte: str = Field(description="Uma linha de apoio embaixo do título da arte. Pode ser vazia")
    laminas: list[Lamina] = Field(description="Só no carrossel, de 5 a 10 lâminas em ordem. Vazia nos outros formatos")
    cenas: list[Cena] = Field(description="Só no Reels, de 3 a 8 cenas em ordem. Vazia nos outros formatos")


# ---------- Produção: Designer ----------

class Design(BaseModel):
    modelo: str = Field(description="Nome de um dos modelos de arte permitidos pro formato")
    fonte: str = Field(description="moderna, classica ou forte")
    fundo: str = Field(description="principal, neutro ou escuro: qual cor da marca vai no fundo")
    foto: str = Field(description="Nome do arquivo de uma foto do negócio, ou vazio se não usar foto")
    fotos_das_cenas: list[str] = Field(description="Só no Reels: um arquivo de foto por cena, na ordem (vazio pra cena sem foto)")
    destaque: str = Field(description="Palavra ou expressão curta do título pra pintar na cor de destaque, copiada igual. Pode ser vazia")
    alt: str = Field(description="Texto alternativo da arte em uma frase, pra leitor de tela")
    por_que: str = Field(description="Por que esse modelo e essas cores, em uma frase")


# ---------- Produção: Revisor ----------

class Problema(BaseModel):
    onde: str = Field(description="Onde está: legenda, hashtags, título da arte, lâmina N, cena N ou arte")
    o_que: str = Field(description="O que está errado, em uma frase")
    correcao: str = Field(description="A correção exata a fazer")
    quem: str = Field(description="Copywriter ou Designer")


class CorrecaoDireta(BaseModel):
    antes: str = Field(description="Trecho exato com erro pequeno de português, copiado igual")
    depois: str = Field(description="O mesmo trecho corrigido")


class Revisao(BaseModel):
    fatos_sem_origem: list[str] = Field(description="Cada número, preço, prazo, nome, promoção ou detalhe de produto "
                                        "(sabor, decoração, ingrediente, material) que não está nas diretrizes, no plano "
                                        "nem na pesquisa, copiado igual do texto. Vazia se tudo tem origem")
    frases_de_ia: list[str] = Field(description="Trechos com cara de texto de IA (trio ritmado, 'não é X, é Y', frase de "
                                    "efeito, chavão de propaganda), copiados iguais. Vazia se não houver")
    resultado: str = Field(description="aprovado ou ajustar")
    problemas: list[Problema] = Field(description="O que precisa voltar pro Copywriter ou pro Designer. Vazia se aprovado")
    correcoes_diretas: list[CorrecaoDireta] = Field(description="Erros pequenos de português que o próprio Revisor corrige")
    observacao: str = Field(description="Uma frase pro dono sobre o conteúdo, ou vazia")
