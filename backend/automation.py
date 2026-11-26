"""Motor de automação do atendimento.

Fluxo (cada etapa aparece como IA ou REGRA nos "bastidores"):
  1. Validação e proteção de dados ...... REGRA (CPF/cartão mascarados antes de tudo)
  2. Classificação ...................... IA (Gemini), com classificador por REGRA como reserva
  3. Regras de encaminhamento ........... REGRA (sempre rodam; a IA não consegue desligá-las)
  4. Busca no FAQ ....................... REGRA (busca determinística por palavras-chave)
  5. Redação da resposta ................ IA, restrita aos artigos encontrados
  6. Validação da resposta .............. REGRA (fonte citada, valores, dados pessoais, confiança)
  7. Registro + chamado/oportunidade .... REGRA

Regras de comportamento da IA (definidas pela empresa):
  Informação inexistente ... não inventar → encaminha para humano
  Preços ................... nunca criar valores ou descontos → validação de valores
  Negociação ............... encaminhar ao comercial (oportunidade, prioridade alta)
  Dados pessoais ........... pedir só o necessário → máscara de CPF/cartão + bloqueio de pedidos sensíveis
  Reclamações financeiras .. encaminhar ao financeiro (prioridade alta)
  Cancelamentos ............ chamado para análise humana (prioridade alta)
  Contratos ................ não interpretar nem prometer alterações → comercial (prioridade alta)
  Baixa confiança .......... não responder automaticamente
  Fora do escopo ........... informar que precisa de atendimento especializado
  Pedido de vendedor ....... criar oportunidade comercial
"""
import json
import math
import re
import time
import unicodedata
from pathlib import Path

from . import database as db
from . import llm

KB: list[dict] = json.loads((Path(__file__).parent / "knowledge_base.json").read_text(encoding="utf-8"))

CATEGORIAS = ["duvida_comercial", "suporte_tecnico", "reclamacao", "cancelamento_reembolso", "fora_escopo", "ambigua"]
URGENCIAS = ["baixa", "media", "alta", "critica"]
SENTIMENTOS = ["positivo", "neutro", "negativo", "muito_negativo"]
ENCAMINHAMENTOS_IA = ["nenhum", "humano", "negociacao", "orcamento", "agendamento", "financeiro", "contrato"]
CONFIANCA_MINIMA = 0.7

# ---------------------------------------------------------------- utilidades

def normalizar(txt: str) -> str:
    txt = unicodedata.normalize("NFKD", txt.lower())
    return "".join(ch for ch in txt if not unicodedata.combining(ch))


def _tem(txt_norm: str, termos: list[str]) -> list[str]:
    # Termos curtos (até 5 letras) exigem a palavra inteira: "conta" não pode casar com "contato".
    return [t for t in termos
            if re.search(r"\b" + re.escape(normalizar(t)) + (r"\b" if len(t) <= 5 else ""), txt_norm)]


# ------------------------------------------------------------- termos das regras fixas
TERMOS_JURIDICOS = ["procon", "advogado", "processo judicial", "processar", "justica", "reclame aqui", "denuncia"]
TERMOS_FINANCEIRO = ["cobranca indevida", "cobrado indevidamente", "cobraram indevidamente", "cobrado duas vezes",
                     "cobrada duas vezes", "cobraram duas vezes", "cobranca em duplicidade", "cobranca duplicada",
                     "duplicidade", "paguei duas vezes", "cobraram a mais", "cobrado a mais", "cobrada a mais",
                     "valor errado", "fatura errada", "boleto errado", "cobranca errada", "nao reconheco",
                     "negociar o atraso", "negociar a divida", "negociar minha divida", "divida"]
TERMOS_CANCELAMENTO = ["cancelar", "cancelamento", "reembolso", "estorno", "estornar", "chargeback",
                       "dinheiro de volta", "devolucao do valor", "rescindir", "rescisao"]
TERMOS_CONTRATO = ["alterar o contrato", "alterar contrato", "alteracao contratual", "alteracao no contrato",
                   "mudar o contrato", "mudar contrato", "mudanca no contrato", "aditivo", "rever o contrato",
                   "revisar o contrato", "renegociar o contrato", "renegociar contrato", "descumpriu",
                   "descumprimento", "quebra de contrato", "nao cumpriram", "clausula"]
TERMOS_NEGOCIACAO = ["negociar", "negociacao", "condicao especial", "condicoes especiais", "condicao melhor",
                     "condicoes melhores", "mais barato", "baixar o preco", "baixar o valor", "abaixar", "abatimento",
                     "contraproposta", "melhor preco", "cobrir a oferta", "concorrente", "desconto maior",
                     "mais desconto", "dar um desconto", "me da um desconto", "me de um desconto",
                     "conseguir um desconto", "consigo um desconto", "algum desconto extra"]
TERMOS_ORCAMENTO = ["quero contratar", "gostaria de contratar", "queremos contratar", "tenho interesse",
                    "temos interesse", "interesse em contratar", "quero um orcamento", "quero orcamento",
                    "preciso de um orcamento", "solicitar um orcamento", "solicitar orcamento", "pedir um orcamento",
                    "gostaria de um orcamento", "me manda uma proposta", "me envie uma proposta",
                    "enviar uma proposta", "quero uma proposta", "receber uma proposta", "fazer uma cotacao",
                    "quero uma cotacao", "quero fechar", "vamos fechar"]
TERMOS_AGENDAMENTO = ["falar com um vendedor", "falar com vendedor", "falar com o vendedor", "falar com o comercial",
                      "falar com comercial", "falar com um consultor", "falar com consultor", "falar com o consultor",
                      "agendar uma reuniao", "agendar reuniao", "marcar uma reuniao", "marcar reuniao",
                      "agendar uma visita", "marcar uma visita", "agendar uma apresentacao",
                      "agendar uma demonstracao", "me liga", "me ligue", "me ligar", "entrem em contato comigo",
                      "entre em contato comigo", "vendedor", "consultor comercial"]
TERMOS_ESCALONAMENTO = ["falar com um responsavel", "falar com o responsavel", "falar com responsavel",
                        "quero um responsavel", "chama um responsavel", "gerente", "supervisor", "supervisora",
                        "coordenador", "coordenadora", "seu chefe", "falar com o dono", "diretor"]
TERMOS_HUMANO = ["falar com um atendente", "falar com atendente", "falar com o atendente", "falar com uma pessoa",
                 "falar com alguem", "falar com um humano", "falar com humano", "atendente humano",
                 "atendimento humano", "pessoa de verdade", "quero um atendente", "chama um atendente",
                 "me transfere", "transferir para um atendente", "robo"]
TERMOS_IRRITACAO = ["absurdo", "pessimo", "pessima", "ridiculo", "vergonha", "lixo", "palhacada", "descaso",
                    "inaceitavel", "horrivel", "nunca mais", "to cansado", "estou cansado", "revoltado",
                    "incompetente", "porcaria", "raiva", "indignado"]
RE_SAUDACAO = re.compile(r"(oi+e?|ola|opa|e ai|eai|bom dia|boa tarde|boa noite|hello|hey)"
                         r"(,? (tudo bem|tudo bom|td bem|como vai))?|tudo bem|tudo bom")
TERMOS_FORA_ESCOPO = ["previsao do tempo", "futebol", "receita de", "piada", "capital da", "filme",
                      "horoscopo", "jogo do", "eleicao", "loteria"]


def sinais_de_irritacao(texto: str) -> list[str]:
    n = normalizar(texto)
    sinais = _tem(n, TERMOS_IRRITACAO)
    letras = [c for c in texto if c.isalpha()]
    if len(letras) > 15 and sum(c.isupper() for c in letras) / len(letras) > 0.6:
        sinais.append("TEXTO EM CAIXA ALTA")
    if "!!!" in texto or "???" in texto:
        sinais.append("pontuação excessiva")
    return sinais


# ------------------------------------------------------------- dados pessoais
RE_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
RE_CARTAO = re.compile(r"\b(?:\d[ -]?){12,15}\d\b")
RE_PEDIDO_SENSIVEL = re.compile(
    r"\b(informe|informar|envie|enviar|mande|mandar|passe|passar|digite|confirme|confirmar|forneca|fornecer|"
    r"compartilhe|me diga|preciso d[oea]s?|qual (?:e )?(?:o |a )?seu|qual (?:e )?(?:o |a )?sua)\b"
    r"\W+(?:\w+\W+){0,4}?(cpf|senha|numero do cartao|cartao de credito|dados do cartao|codigo de seguranca|cvv|rg|"
    r"dados bancarios|conta bancaria)\b")


def proteger_dados(texto: str) -> tuple[str, list[str]]:
    """Mascara CPF e cartão antes de enviar à IA ou gravar no banco (LGPD: só o necessário)."""
    achados = []
    if RE_CARTAO.search(texto):
        texto, achados = RE_CARTAO.sub("[cartão removido]", texto), achados + ["cartão"]
    if RE_CPF.search(texto):
        texto, achados = RE_CPF.sub("[CPF removido]", texto), achados + ["CPF"]
    return texto, achados


RE_NEGACAO = re.compile(r"\b(nao|nunca|jamais|evite|sem)\W+(?:\w+\W+){0,2}$")


def pede_dado_sensivel(resposta: str) -> bool:
    """True se a resposta PEDE um dado sensível. Avisos como "não envie sua senha" são permitidos."""
    n = normalizar(resposta)
    return any(not RE_NEGACAO.search(n[max(0, m.start() - 30):m.start()]) for m in RE_PEDIDO_SENSIVEL.finditer(n))


# ------------------------------------------------------------- valores (preços/descontos)
RE_NUMERO = re.compile(r"(R\$\s*)?(\d+(?:[.,]\d+)*)(\s*%)?")


def _norm_num(s: str) -> str:
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return f"{float(s):g}"
    except ValueError:
        return s


def valores_fora_da_fonte(resposta: str, artigos: list[dict], mensagem: str = "") -> list[str]:
    """Valores (R$, %, números de 2+ dígitos) da resposta que não existem nos artigos nem na mensagem do cliente."""
    fonte = " ".join(a["conteudo"] for a in artigos) + " " + mensagem
    permitidos = {_norm_num(m.group(2)) for m in RE_NUMERO.finditer(fonte)}
    suspeitos = []
    for m in RE_NUMERO.finditer(resposta):
        relevante = m.group(1) or m.group(3) or len(re.sub(r"\D", "", m.group(2))) >= 2
        if relevante and _norm_num(m.group(2)) not in permitidos:
            suspeitos.append(m.group(0).strip())
    return suspeitos


# ------------------------------------------------------- 2. classificação
PROMPT_CLASSIFICACAO = """Você é um classificador de mensagens de clientes da Dino Tech, empresa de soluções de tecnologia,
infraestrutura de TI e suporte técnico para empresas.
Classifique a mensagem e responda APENAS com JSON:
{
  "categoria": um de %s,
  "urgencia": um de %s,
  "sentimento": um de %s,
  "encaminhamento": um de %s,
  "resumo": "uma frase objetiva com o pedido do cliente",
  "dados_faltantes": "o que falta para atender, ou vazio"
}
Categorias:
- duvida_comercial: a empresa, serviços, preços, orçamentos, planos, contratação, pagamento, prazos, contratos, negociação.
- suporte_tecnico: senha, acesso, abrir chamado, internet/rede lenta, sistema fora do ar, VPN, recuperar arquivo.
- reclamacao: cliente insatisfeito relatando problema/serviço ruim.
- cancelamento_reembolso: quer cancelar, reembolso, estorno.
- fora_escopo: nada a ver com a empresa ou seus serviços.
- ambigua: mensagem vaga/incompleta, impossível saber o que o cliente quer (ex.: "oi", "ajuda", "não funciona").
Encaminhamento (use "nenhum" para perguntas apenas informativas, como "quanto custa?" ou "como funciona?"):
- negociacao: o cliente quer NEGOCIAR valores, descontos ou condições especiais.
- orcamento: o cliente quer CONTRATAR um serviço ou RECEBER uma proposta/orçamento.
- humano: o cliente pede para falar com um ATENDENTE/pessoa (não é pedido de vendedor).
- agendamento: o cliente quer falar com um VENDEDOR/consultor comercial ou AGENDAR uma reunião comercial.
- financeiro: o cliente relata cobrança indevida, duplicada ou valor errado.
- contrato: o cliente pede alteração no contrato, interpretação de cláusula ou relata descumprimento.
Urgência: critica = risco jurídico/financeiro ou operação do cliente parada; alta = cliente irritado ou bloqueado;
media = problema com contorno; baixa = dúvida informativa.""" % (CATEGORIAS, URGENCIAS, SENTIMENTOS, ENCAMINHAMENTOS_IA)


def classificar_por_regras(texto: str) -> dict:
    n = normalizar(texto)
    irrit = sinais_de_irritacao(texto)
    hits = buscar_base(texto)
    palavras = re.findall(r"\w+", n)
    if _tem(n, TERMOS_CANCELAMENTO):
        cat, urg = "cancelamento_reembolso", "alta"
    elif irrit:
        cat, urg = "reclamacao", "alta"
    elif _tem(n, TERMOS_FORA_ESCOPO):
        cat, urg = "fora_escopo", "baixa"
    elif hits:
        cat = hits[0]["categoria"] if hits[0]["categoria"] in CATEGORIAS else "duvida_comercial"
        urg = "media" if cat == "suporte_tecnico" else "baixa"
    elif _tem(n, TERMOS_NEGOCIACAO + TERMOS_ORCAMENTO + TERMOS_AGENDAMENTO + TERMOS_CONTRATO + TERMOS_FINANCEIRO):
        cat, urg = "duvida_comercial", "media"
    elif len(palavras) <= 4:
        cat, urg = "ambigua", "baixa"
    else:
        cat, urg = "suporte_tecnico", "media"
    sent = "muito_negativo" if len(irrit) >= 2 else "negativo" if irrit else "neutro"
    return {"categoria": cat, "urgencia": urg, "sentimento": sent, "encaminhamento": "nenhum",
            "resumo": texto.strip()[:160], "dados_faltantes": ""}


def _conversa(historico: list[dict]) -> str:
    if not historico:
        return ""
    linhas = "\n".join(f"Cliente: {h['mensagem']}\nAtendente: {h['resposta']}" for h in historico)
    return f"CONVERSA ANTERIOR (contexto; classifique/responda só a mensagem atual):\n{linhas}\n\n"


def classificar(texto: str, historico: list[dict] | None = None) -> tuple[dict, str]:
    r = llm.gerar_json(f"{_conversa(historico or [])}Mensagem atual do cliente:\n\"\"\"{texto}\"\"\"", PROMPT_CLASSIFICACAO)
    if r and r.get("categoria") in CATEGORIAS and r.get("urgencia") in URGENCIAS:
        if r.get("sentimento") not in SENTIMENTOS:
            r["sentimento"] = "neutro"
        if r.get("encaminhamento") not in ENCAMINHAMENTOS_IA:
            r["encaminhamento"] = "nenhum"
        return r, "gemini"
    return classificar_por_regras(texto), "regras"


# ------------------------------------------------------- 4. base de conhecimento (FAQ)

def buscar_base(texto: str, k: int = 2) -> list[dict]:
    """Busca determinística: pontua cada artigo pelas palavras-chave encontradas."""
    n = normalizar(texto)
    pontuados = []
    for art in KB:
        score = len(_tem(n, art["palavras_chave"]))
        if score:
            pontuados.append((score, art))
    pontuados.sort(key=lambda x: -x[0])
    return [a for _, a in pontuados[:k]]


# ------------------------------------------------------- 5. redação da resposta
PROMPT_RESPOSTA = """Você é o assistente virtual da Dino Tech respondendo no WhatsApp.
REGRAS OBRIGATÓRIAS:
1. Use SOMENTE as informações dos ARTIGOS. Se a resposta não estiver nos artigos, não invente: retorne "coberto": false.
2. Preços e descontos: cite apenas valores que aparecem nos artigos, exatamente como estão. Nunca calcule totais
   nem crie valores, descontos ou condições.
3. Não negocie e não ofereça condições especiais.
4. Contratos: não interprete cláusulas nem prometa alterações; apenas repita o que o artigo diz.
5. Dados pessoais: nunca peça CPF, senha, dados de cartão ou bancários. Peça só o mínimo necessário.
6. Tom cordial, próximo e objetivo, como um bom atendente de WhatsApp: até 4 frases, português do Brasil, sem markdown.
   Responda direto ao que foi perguntado (não repita o artigo inteiro). Cumprimente pelo primeiro nome só na
   primeira mensagem da conversa; depois, não repita saudações. Use a conversa anterior apenas como contexto.
7. "confianca": número de 0 a 1 indicando o quanto os artigos respondem COMPLETAMENTE à pergunta
   (1 = resposta direta no artigo; abaixo de 0.7 = resposta parcial ou incerta).
Responda APENAS com JSON: {"coberto": true|false, "confianca": 0.0, "resposta": "...", "fontes": ["<id do artigo usado>", ...]}"""


def redigir_resposta(texto: str, nome: str | None, artigos: list[dict],
                     historico: list[dict] | None = None) -> tuple[dict, str]:
    contexto = "\n\n".join(f"[{a['id']}] {a['pergunta']}\n{a['conteudo']}" for a in artigos)
    primeira = "sim" if not historico else "não"
    r = llm.gerar_json(
        f"ARTIGOS:\n{contexto}\n\n{_conversa(historico or [])}Cliente: {nome or 'cliente'}"
        f" (primeira mensagem da conversa: {primeira})\nMensagem atual: \"\"\"{texto}\"\"\"",
        PROMPT_RESPOSTA,
    )
    ids_validos = {a["id"] for a in artigos}
    if r and isinstance(r.get("coberto"), bool) and isinstance(r.get("resposta"), str):
        r["fontes"] = [f for f in r.get("fontes", []) if f in ids_validos]
        try:
            r["confianca"] = float(r.get("confianca"))
        except (TypeError, ValueError):
            r["confianca"] = 0.0  # sem nota de confiança = não confiamos
        return r, "gemini"
    # Reserva sem IA: devolve o trecho literal do artigo que trata da pergunta (zero risco de alucinação).
    a = artigos[0]
    saud = "" if historico else (f"Olá, {nome.split()[0]}! " if nome else "Olá! ")
    return {"coberto": True, "confianca": 1.0, "resposta": f"{saud}{trecho_relevante(texto, a['conteudo'])}",
            "fontes": [a["id"]]}, "regras"


PALAVRAS_VAZIAS = {"qual", "quais", "como", "voces", "voce", "para", "pelo", "pela", "sobre", "tenho", "minha",
                   "meu", "isso", "esse", "essa", "quero", "gostaria", "muito", "desde", "quanto", "quando", "onde",
                   "ainda", "fazer", "faz", "tem", "posso", "pode", "preciso"}


def trecho_relevante(pergunta: str, conteudo: str, maximo: int = 3) -> str:
    """Frases do artigo que respondem à pergunta (na ordem original); o artigo inteiro se nenhuma casar."""
    radicais = {p[:5] for p in re.findall(r"\w{4,}", normalizar(pergunta)) if p not in PALAVRAS_VAZIAS}
    frases = re.split(r"(?<=[.!?])\s+", conteudo.strip())
    notas = [sum(r in normalizar(f) for r in radicais) for f in frases]
    melhor = max(notas, default=0)
    if melhor == 0 or len(frases) == 1:
        return conteudo
    corte = max(1, math.ceil(melhor * 0.6))  # frases com pelo menos 60% da pontuação da melhor
    escolhidas = sorted(sorted(range(len(frases)), key=lambda i: -notas[i])[:maximo])
    return " ".join(frases[i] for i in escolhidas if notas[i] >= corte)


# ------------------------------------------------------- respostas e destinos fixos
# {nome} vira ", Ana" (primeiro nome do cliente) ou some quando não há nome; {t} é o protocolo.
# Prazos alinhados ao SLA publicado no FAQ (PRZ-02).
PRAZO = {"critica": "em até 1 hora", "alta": "em até 4 horas", "media": "em até 8 horas úteis", "baixa": "em até 2 dias úteis"}
MSG_TRANSBORDO = {
    "critica": "Entendi a importância do seu caso{nome}. Encaminhei agora para um especialista da nossa equipe "
               "(protocolo #{t}) e o retorno é prioritário, em até 1 hora.",
    "alta": "Sinto muito pelo transtorno{nome}. Encaminhei seu caso para um atendente da nossa equipe (protocolo #{t}) "
            "e o retorno é em até 4 horas.",
    "media": "Obrigado pela mensagem{nome}! Essa resposta precisa de alguém da nossa equipe, então já encaminhei "
             "(protocolo #{t}). O retorno é em até 8 horas úteis.",
    "baixa": "Obrigado pela mensagem{nome}! Essa resposta precisa de alguém da nossa equipe, então já encaminhei "
             "(protocolo #{t}). O retorno é em até 2 dias úteis.",
}
MSG_JA_EM_ATENDIMENTO = ("Pode deixar{nome}: seu atendimento já está com a nossa equipe (protocolo #{t}) e acrescentei "
                         "esta mensagem a ele, para ninguém precisar perguntar de novo. O retorno é {prazo}.")
MSG_AMBIGUA = ("Olá! Quero te ajudar, mas preciso de um pouco mais de detalhe. 😊 Você precisa de: "
               "1) suporte técnico ou abrir um chamado, 2) conhecer nossos serviços, planos e orçamentos, ou "
               "3) ajuda com pagamentos e contratos? Pode descrever o que aconteceu.")
MSG_FORA_ESCOPO = ("Esse assunto precisa de um atendimento especializado e está fora do que consigo responder por aqui. "
                   "Posso ajudar com soluções de tecnologia, infraestrutura de TI, suporte técnico, planos, "
                   "contratos e pagamentos da Dino Tech.")

# motivo → setor de destino, tipo (chamado ou oportunidade comercial), prioridade, rótulo e mensagem ao cliente.
# setor/prioridade None = definidos pela categoria/urgência da mensagem.
DESTINOS = {
    "risco_juridico": ("atendimento", "chamado", "critica", "Menção a Procon/jurídico", None),
    "financeiro": ("financeiro", "chamado", "alta", "Reclamação financeira",
                   "Sinto muito pelo transtorno{nome}. Já encaminhei seu caso ao nosso time financeiro "
                   "(protocolo #{t}), que vai analisar a cobrança e retornar em até 4 horas. Se tiver o número "
                   "da fatura, pode me mandar aqui que eu anexo ao atendimento."),
    "cancelamento_reembolso": ("comercial", "chamado", "alta", "Cancelamento/reembolso",
                               "Recebi seu pedido{nome}. Cancelamentos e reembolsos são analisados pela nossa equipe, "
                               "que vai falar com você em até 4 horas (protocolo #{t}). Se quiser, me conte o motivo "
                               "que eu já deixo anotado para eles."),
    "contrato": ("comercial", "chamado", "alta", "Questão contratual",
                 "Entendi{nome}. Alterações e dúvidas sobre cláusulas de contrato são tratadas pela nossa equipe "
                 "comercial, então já encaminhei seu caso (protocolo #{t}). O retorno é em até 4 horas."),
    # cliente insatisfeito = risco de perder o cliente → prioridade crítica, um responsável em até 1 hora
    "cliente_insatisfeito": ("atendimento", "chamado", "critica", "Alta insatisfação do cliente",
                             "Sinto muito{nome}, entendo sua frustração. Já acionei um responsável da nossa equipe "
                             "com prioridade máxima (protocolo #{t}), e ele vai falar com você em até 1 hora. "
                             "Enquanto isso, pode me contar o que aconteceu?"),
    "escalonamento": ("atendimento", "chamado", "critica", "Cliente pediu um responsável",
                      "Claro{nome}, entendo. Já acionei um responsável da nossa equipe com prioridade máxima "
                      "(protocolo #{t}), e ele vai falar com você em até 1 hora. Pode me contar o que aconteceu, "
                      "para ele já chegar sabendo do seu caso?"),
    "pedido_humano": ("atendimento", "chamado", "alta", "Cliente pediu atendente humano",
                      "Claro{nome}! Já chamei um atendente da nossa equipe para continuar com você (protocolo #{t}), "
                      "e o retorno é em até 4 horas. Me conta o assunto, para ele já chegar sabendo?"),
    "negociacao": ("comercial", "oportunidade", "alta", "Negociação de valores/condições",
                   "Boa pergunta{nome}! Condições especiais e descontos são definidos pelo nosso time de vendas, "
                   "então já passei seu pedido para um consultor (protocolo #{t}). Ele retorna com prioridade, "
                   "em até 4 horas."),
    "orcamento": ("comercial", "oportunidade", "media", "Pedido de orçamento/contratação",
                  "Que ótimo{nome}! Registrei seu interesse e um consultor comercial vai falar com você em até "
                  "1 dia útil para entender sua necessidade e enviar a proposta (protocolo #{t})."),
    "agendamento": ("comercial", "oportunidade", "media", "Pedido para falar com vendedor",
                    "Combinado{nome}! Um consultor comercial vai entrar em contato em até 1 dia útil para agendar "
                    "a conversa (protocolo #{t})."),
    "sem_cobertura_kb": (None, "chamado", None, "Assunto não coberto pelo FAQ", None),
    "baixa_confianca": (None, "chamado", None, "Baixa confiança na resposta da IA", None),
}
SETOR_POR_CATEGORIA = {"duvida_comercial": "comercial", "suporte_tecnico": "suporte"}
ORDEM_URGENCIA = {u: i for i, u in enumerate(URGENCIAS)}

# ------------------------------------------------------- mensagens conversacionais (IA + fatos fixos)
# A IA escreve o acolhimento e UMA pergunta para entender o problema; os FATOS (protocolo, setor, prazo)
# são sempre acrescentados por regra. Se a IA falhar ou escrever algo proibido, usamos o texto pronto.
FATOS = {
    "financeiro": "Já encaminhei ao nosso time financeiro (protocolo #{t}), que vai analisar e retornar em até 4 horas.",
    "cancelamento_reembolso": "Registrei seu pedido no protocolo #{t} e nossa equipe vai falar com você em até 4 horas.",
    "contrato": "Encaminhei para a equipe comercial, que cuida dos contratos (protocolo #{t}); o retorno é em até 4 horas.",
    "cliente_insatisfeito": "Já acionei um responsável da nossa equipe com prioridade máxima (protocolo #{t}), "
                            "e ele vai falar com você em até 1 hora.",
    "escalonamento": "Já acionei um responsável da nossa equipe com prioridade máxima (protocolo #{t}), "
                     "e ele vai falar com você em até 1 hora.",
    "pedido_humano": "Já chamei um atendente para continuar com você (protocolo #{t}); o retorno é em até 4 horas.",
    "negociacao": "Já passei seu pedido para um consultor (protocolo #{t}), que retorna com prioridade em até 4 horas.",
    "orcamento": "Registrei seu interesse (protocolo #{t}) e um consultor comercial vai falar com você em até 1 dia útil.",
    "agendamento": "Um consultor comercial vai entrar em contato em até 1 dia útil para agendar a conversa (protocolo #{t}).",
    "sem_cobertura_kb": "Encaminhei sua pergunta para um especialista (protocolo #{t}), que responde {prazo}.",
    "baixa_confianca": "Encaminhei sua pergunta para um especialista (protocolo #{t}), que responde {prazo}.",
    "continuacao": "Já anexei isso ao seu protocolo #{t}, e o retorno da equipe é {prazo}.",
}
SITUACOES = {
    "cliente_insatisfeito": "O cliente está insatisfeito. Um responsável humano já foi acionado com prioridade. "
                            "Acolha a frustração dele sem se justificar e pergunte o que aconteceu.",
    "escalonamento": "O cliente pediu para falar com um responsável/supervisor, que já foi acionado. "
                     "Acolha e pergunte o que aconteceu, para o responsável já chegar sabendo.",
    "pedido_humano": "O cliente pediu um atendente humano, que já foi acionado. Pergunte o assunto para adiantar.",
    "financeiro": "O cliente relata um problema de cobrança; o financeiro já foi acionado. Acolha e peça a "
                  "informação que ajuda a análise (qual fatura ou cobrança, sem pedir dados de cartão).",
    "cancelamento_reembolso": "O cliente quer cancelar ou pedir reembolso; a equipe vai analisar. Acolha sem tentar "
                              "convencer e pergunte, com cuidado, o motivo (pode ser algo que conseguimos resolver).",
    "contrato": "O cliente tem uma questão sobre contrato; a equipe comercial foi acionada. Pergunte o que ele precisa.",
    "negociacao": "O cliente quer negociar condições; um consultor foi acionado. Pergunte o tamanho da empresa ou "
                  "quantos usuários, para o consultor preparar a proposta.",
    "orcamento": "O cliente quer contratar/receber proposta; um consultor foi acionado. Pergunte qual é a necessidade "
                 "principal (suporte, infraestrutura ou sistema) e o porte da empresa.",
    "agendamento": "O cliente quer falar com um vendedor; um consultor foi acionado. Pergunte o melhor período do dia "
                   "para o contato.",
    "sem_cobertura_kb": "Não temos essa informação na base; um especialista vai responder. Pergunte um detalhe que "
                        "ajude o especialista a responder melhor.",
    "baixa_confianca": "Não temos certeza da resposta; um especialista vai responder. Pergunte um detalhe que ajude.",
    "continuacao": "O cliente já tem um protocolo aberto e acabou de mandar mais informações. Mostre que entendeu "
                   "o que ele contou (com as palavras dele). NÃO pergunte de novo o que aconteceu: se ainda faltar "
                   "um detalhe útil (quando, onde, quem foi afetado), pergunte só ele; se não faltar, deixe a "
                   "pergunta vazia.",
    "ambigua": "A mensagem está vaga e ainda não há chamado aberto. Somos uma empresa de TI: tente entender o problema "
               "com uma pergunta específica baseada no que o cliente escreveu (ex.: o que não funciona, desde quando, "
               "se afeta mais pessoas).",
    "fora_escopo": "O cliente perguntou algo que a Dino Tech NÃO faz. Diga isso com gentileza e, se houver relação, "
                   "mencione o serviço nosso mais próximo, usando SOMENTE esta lista: {servicos}. "
                   "Na pergunta, ofereça ajuda com tecnologia.",
}
PROMPT_CONVERSA = """Você é o assistente virtual da Dino Tech (soluções de tecnologia, infraestrutura de TI e suporte
técnico para empresas), conversando pelo WhatsApp.
SITUAÇÃO: {situacao}
Escreva como um atendente humano experiente e caloroso: mostre que entendeu o que o cliente disse (use as palavras dele)
e faça UMA pergunta curta e útil.
REGRAS OBRIGATÓRIAS:
- NÃO escreva números, prazos, valores, horários nem protocolo (o sistema acrescenta esses fatos).
- NÃO diga que acionou, chamou ou encaminhou alguém (o sistema já informa isso logo depois do seu texto).
- Só cumprimente ("olá", "oi") se for a primeira mensagem da conversa.
- NÃO prometa reembolso, desconto, cancelamento, alteração de contrato nem que o problema será resolvido.
- NÃO peça CPF, senha nem dados de cartão.
- Não se justifique nem culpe o cliente. Português do Brasil, sem markdown, sem exageros.
Responda APENAS com JSON: {{"acolhimento": "1 a 2 frases", "pergunta": "1 frase terminando com ? (ou vazio)"}}"""
RE_JA_ENCAMINHOU = re.compile(r"\b(acionei|acionamos|encaminhei|encaminhamos|chamei|chamamos|protocolo)\b")
RE_PROMESSA = re.compile(r"\b(vamos|iremos|vou|garanto|garantimos|prometo|com certeza|ja)\b\W+(?:\w+\W+){0,5}?"
                         r"(reembols|estorn|desconto|cancelad|alterad|devolv|isent|resolvid|gratuit)")


def conversar(situacao: str, texto: str, nome: str | None, historico: list[dict]) -> tuple[str, str] | None:
    """Acolhimento + pergunta escritos pela IA, validados por regra. None = usar o texto pronto."""
    if situacao == "fora_escopo":
        # sem a numeração "1) 2) 3)", que a IA copiaria e a validação (sem números) rejeitaria
        servicos = re.sub(r"\d\)\s*", "", next(a["conteudo"] for a in KB if a["id"] == "SRV-01"))
        desc = SITUACOES[situacao].format(servicos=servicos)
    else:
        desc = SITUACOES[situacao]
    r = llm.gerar_json(f"{_conversa(historico)}Cliente: {nome or 'cliente'} "
                       f"(primeira mensagem da conversa: {'sim' if not historico else 'não'})\n"
                       f"Mensagem atual: \"\"\"{texto}\"\"\"", PROMPT_CONVERSA.format(situacao=desc))
    if not r or not isinstance(r.get("acolhimento"), str) or not isinstance(r.get("pergunta"), str):
        return None
    acolhimento, pergunta = r["acolhimento"].strip(), r["pergunta"].strip()
    tudo = f"{acolhimento} {pergunta}"
    if (not acolhimento or re.search(r"\d", tudo) or pede_dado_sensivel(tudo)
            or RE_PROMESSA.search(normalizar(tudo)) or len(tudo) > 420):
        return None
    if RE_JA_ENCAMINHOU.search(normalizar(acolhimento)):
        # a IA repetiu o encaminhamento: tenta ficar só com as frases que não falam disso
        frases = [f for f in re.split(r"(?<=[.!])\s+", acolhimento) if not RE_JA_ENCAMINHOU.search(normalizar(f))]
        if not frases:
            return None
        acolhimento = " ".join(frases)
    return acolhimento, (pergunta if pergunta.endswith("?") else "")


def regra_de_encaminhamento(n: str, texto: str, cls: dict) -> tuple[str | None, str]:
    """Regras fixas, na ordem de prioridade. Retorna (motivo, explicação) ou (None, '')."""
    ia = cls.get("encaminhamento", "nenhum")
    irrit = sinais_de_irritacao(texto)
    checagens = [
        ("risco_juridico", _tem(n, TERMOS_JURIDICOS), False),
        ("financeiro", _tem(n, TERMOS_FINANCEIRO), ia == "financeiro"),
        ("cancelamento_reembolso", _tem(n, TERMOS_CANCELAMENTO), cls["categoria"] == "cancelamento_reembolso"),
        ("contrato", _tem(n, TERMOS_CONTRATO), ia == "contrato"),
        ("cliente_insatisfeito", irrit if len(irrit) >= 2 else [],
         cls["sentimento"] == "muito_negativo" or cls["categoria"] == "reclamacao"),
        # Atendente, orçamento e vendedor só por pedido explícito (termos): nos testes, a IA sugeria
        # "atendente" para perguntas que o FAQ responde (ex.: "minha internet está lenta").
        ("escalonamento", _tem(n, TERMOS_ESCALONAMENTO), False),
        ("pedido_humano", _tem(n, TERMOS_HUMANO), False),
        ("negociacao", _tem(n, TERMOS_NEGOCIACAO), ia == "negociacao"),
        ("orcamento", _tem(n, TERMOS_ORCAMENTO), False),
        ("agendamento", _tem(n, TERMOS_AGENDAMENTO), False),
    ]
    # 1º as regras por termos (determinísticas); só depois os sinais da IA, na mesma ordem de prioridade.
    for motivo, termos, _ in checagens:
        if termos:
            return motivo, f"termos: {', '.join(termos)}"
    for motivo, _, pela_ia in checagens:
        if pela_ia:
            return motivo, "identificado pela IA"
    return None, ""


# ------------------------------------------------------- fluxo principal

def processar_mensagem(texto: str, nome: str | None = None, telefone: str | None = None, canal: str = "whatsapp") -> dict:
    t0 = time.perf_counter()
    etapas: list[dict] = []

    def etapa(nome_etapa, detalhe, tipo):
        etapas.append({"etapa": nome_etapa, "detalhe": detalhe, "tipo": tipo})

    # 1. validação + proteção de dados pessoais
    texto, removidos = proteger_dados((texto or "").strip())
    if removidos:
        etapa("Proteção de dados", f"{' e '.join(removidos)} mascarado(s) antes da IA e do banco", "regra")
    historico = db.historico_cliente(telefone)  # memória: últimas trocas deste cliente na última hora
    vocativo = f", {nome.split()[0]}" if nome and nome.strip() else ""
    if RE_SAUDACAO.fullmatch(normalizar(texto).strip(" !.,?😊🙂👋")):
        # saudação pura: boas-vindas imediatas, sem gastar chamada de IA
        etapa("Saudação", "Mensagem só de cumprimento → boas-vindas (sem IA)", "regra")
        resposta = (f"Olá{vocativo}! 👋 Sou o assistente virtual da Dino Tech. Posso tirar dúvidas sobre nossos "
                    "serviços, planos, prazos e pagamentos, ajudar com suporte técnico ou chamar um atendente. "
                    "Como posso te ajudar?") if not historico else f"Oi{vocativo}! Em que mais posso ajudar?"
        resultado = {"categoria": "ambigua", "urgencia": "baixa", "sentimento": "neutro", "fontes": [],
                     "motivo_transbordo": None, "setor": None, "tipo": None, "status": "aguardando_cliente",
                     "resposta": resposta, "tempo_ms": int((time.perf_counter() - t0) * 1000), "motor": "regras"}
        atendimento_id = db.salvar_atendimento({**resultado, "canal": canal, "cliente_nome": nome,
                                                "cliente_telefone": telefone, "mensagem": texto})
        etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")
        return {**resultado, "atendimento_id": atendimento_id, "ticket_id": None, "etapas": etapas}
    if len(re.findall(r"[a-zA-ZÀ-ÿ]", texto)) < 2:
        etapa("Validação", "Mensagem vazia ou sem texto legível", "regra")
        cls, motor = {"categoria": "ambigua", "urgencia": "baixa", "sentimento": "neutro",
                      "encaminhamento": "nenhum", "resumo": "Mensagem vazia/ilegível"}, "regras"
    else:
        etapa("Validação", "Entrada válida", "regra")
        # 2. classificação
        cls, motor = classificar(texto, historico)
        extra = f" · encaminhamento {cls['encaminhamento']}" if cls.get("encaminhamento", "nenhum") != "nenhum" else ""
        etapa("Classificação", f"{cls['categoria']} · urgência {cls['urgencia']} · sentimento {cls['sentimento']}{extra}",
              "ia" if motor == "gemini" else "regra")

    n = normalizar(texto)
    artigos = buscar_base(texto) if texto else []
    assunto_proprio = bool(artigos)
    protocolo_aberto = db.chamado_aberto_do_cliente(telefone) if historico else None
    if not artigos and texto and historico:
        # pergunta de continuação ("e para 10 usuários?"): busca junto com a mensagem anterior do cliente
        artigos = buscar_base(f"{historico[-1]['mensagem']} {texto}")
    if historico:
        etapa("Memória", f"{len(historico)} mensagem(ns) anterior(es) deste cliente usadas como contexto", "regra")
    resultado = {"categoria": cls["categoria"], "urgencia": cls["urgencia"], "sentimento": cls["sentimento"],
                 "fontes": [], "motivo_transbordo": None, "setor": None, "tipo": None}

    # 3. regras de encaminhamento (determinísticas, prevalecem sobre a IA)
    motivo, porque = regra_de_encaminhamento(n, texto, cls) if texto else (None, "")
    if motivo:
        etapa("Regra de encaminhamento", f"{DESTINOS[motivo][3]} ({porque})", "regra")
        if motivo == "cancelamento_reembolso":
            resultado["categoria"] = "cancelamento_reembolso"
        elif motivo in ("risco_juridico", "cliente_insatisfeito", "escalonamento", "financeiro"):
            resultado["categoria"] = "reclamacao"
        elif motivo in ("negociacao", "orcamento", "agendamento", "contrato") and resultado["categoria"] in ("ambigua", "fora_escopo"):
            resultado["categoria"] = "duvida_comercial"
    elif cls["categoria"] == "ambigua":
        resultado["status"] = "aguardando_cliente"
        if not protocolo_aberto:  # com protocolo aberto, o bloco de continuidade responde
            conv = conversar("ambigua", texto, nome, historico) if texto else None
            if conv:
                etapa("Resposta", "Mensagem vaga → pergunta para entender o problema (sem chamado)", "ia")
                resultado["resposta"] = " ".join(filter(None, conv))
            else:
                etapa("Resposta", "Mensagem ambígua → pedido de esclarecimento (sem chamado)", "regra")
                resultado["resposta"] = (MSG_AMBIGUA if not historico else f"Não entendi bem{vocativo}. Pode me "
                                         "explicar com um pouco mais de detalhe o que você precisa?")
    elif cls["categoria"] == "fora_escopo":
        conv = conversar("fora_escopo", texto, nome, historico)
        if conv:
            etapa("Resposta", "Fora do escopo → explica o que fazemos e oferece ajuda (lista de serviços do FAQ)", "ia")
        else:
            etapa("Resposta", "Fora do escopo → informa que precisa de atendimento especializado", "regra")
        resultado.update(status="fora_escopo", resposta=" ".join(filter(None, conv)) if conv else MSG_FORA_ESCOPO)
    elif protocolo_aberto and not assunto_proprio:
        # ex.: "quero falar agora" logo após pedir atendente → é insistência, não uma pergunta nova
        etapa("Continuidade", "Sem assunto novo e o cliente já tem protocolo aberto", "regra")
        resultado["status"] = "aguardando_cliente"  # o bloco de continuidade anexa ao protocolo
    elif not artigos:
        # 4. FAQ sem resultado: informação inexistente → não inventar
        motivo = "sem_cobertura_kb"
        etapa("Busca no FAQ", "Nenhum artigo relevante encontrado", "regra")
    else:
        etapa("Busca no FAQ", "Artigos: " + ", ".join(a["id"] for a in artigos), "regra")
        # 5. redação
        r, motor_r = redigir_resposta(texto, nome, artigos, historico)
        tipo_r = "ia" if motor_r == "gemini" else "regra"
        # 6. validação da resposta (regras fixas sobre a saída da IA)
        inventados = valores_fora_da_fonte(r["resposta"], artigos, texto)
        if not r["coberto"]:
            motivo = "sem_cobertura_kb"
            etapa("Validação da resposta", "IA indicou que o FAQ não cobre a pergunta", "ia")
        elif not r["fontes"]:
            motivo = "baixa_confianca"
            etapa("Validação da resposta", "Resposta sem citar um artigo válido do FAQ", "regra")
        elif r["confianca"] < CONFIANCA_MINIMA:
            motivo = "baixa_confianca"
            etapa("Validação da resposta", f"Confiança {r['confianca']:.2f} abaixo de {CONFIANCA_MINIMA}", "regra")
        elif inventados:
            motivo = "baixa_confianca"
            etapa("Validação da resposta", f"Valores que não existem no FAQ: {', '.join(inventados)}", "regra")
        elif motor_r == "gemini" and pede_dado_sensivel(r["resposta"]):
            motivo = "baixa_confianca"
            etapa("Validação da resposta", "Resposta pedia dado pessoal sensível (CPF, senha ou cartão)", "regra")
        else:
            conf = f" · confiança {r['confianca']:.2f}" if motor_r == "gemini" else ""
            etapa("Resposta", f"Resposta gerada citando {', '.join(r['fontes'])}{conf}", tipo_r)
            etapa("Validação da resposta", "Fonte, valores e dados pessoais conferidos", "regra")
            resultado.update(status="respondido_ia", resposta=r["resposta"], fontes=r["fontes"])
            motor = motor_r if motor == "regras" else motor

    # 7. encaminhamento: não responde automaticamente → chamado ou oportunidade comercial
    if motivo:
        setor, tipo, prioridade, rotulo, msg = DESTINOS[motivo]
        setor = setor or SETOR_POR_CATEGORIA.get(resultado["categoria"], "atendimento")
        if prioridade is None:
            prioridade = resultado["urgencia"]
        elif ORDEM_URGENCIA[resultado["urgencia"]] > ORDEM_URGENCIA[prioridade] and tipo == "chamado":
            prioridade = resultado["urgencia"]  # nunca rebaixa uma urgência maior
        resultado.update(urgencia=prioridade, setor=setor, tipo=tipo, motivo_transbordo=motivo,
                         status="encaminhado_comercial" if tipo == "oportunidade" else "transbordo_humano")
        resumo = (f"Cliente: {nome or 'não informado'} ({telefone or 's/ telefone'})\n"
                  f"Pedido: {cls.get('resumo') or texto[:160]}\n"
                  f"Categoria: {resultado['categoria']} | Urgência: {prioridade} | Sentimento: {resultado['sentimento']}\n"
                  f"Destino: {setor} ({'oportunidade comercial' if tipo == 'oportunidade' else 'chamado'})\n"
                  f"Motivo: {rotulo}")
        if cls.get("dados_faltantes"):
            resumo += f"\nDados faltantes: {cls['dados_faltantes']}"
        resultado["_ticket"] = (prioridade, rotulo, resumo, artigos[0]["conteudo"] if artigos else None,
                                setor, tipo, msg or MSG_TRANSBORDO[prioridade])

    # continuidade: se o cliente já tem um protocolo aberto, a nova mensagem entra nele (sem abrir outro)
    ticket_id = None
    aberto = None
    if motivo or resultado.get("status") == "aguardando_cliente":
        aberto = db.chamado_aberto_do_cliente(telefone)
        mesmo_assunto = (not motivo or motivo in ("pedido_humano", "cliente_insatisfeito", "escalonamento")
                         or (aberto and resultado.get("setor") == aberto["setor"]))
        if aberto and mesmo_assunto:
            resultado.pop("_ticket", None)
            prioridade = max(aberto["prioridade"], resultado["urgencia"], key=ORDEM_URGENCIA.get)
            ticket_id = aberto["id"]
            if aberto["tipo"] == "oportunidade" and prioridade != "alta":
                prazo = "em até 1 dia útil"
            else:
                prazo = PRAZO[prioridade]
            conv = conversar("continuacao", texto, nome, historico) if texto else None
            if conv:
                resposta = " ".join(filter(None, [conv[0], FATOS["continuacao"].format(t=ticket_id, prazo=prazo),
                                                  conv[1]]))
            else:
                resposta = MSG_JA_EM_ATENDIMENTO.format(nome=vocativo, t=ticket_id, prazo=prazo)
            resultado.update(urgencia=prioridade, setor=aberto["setor"], tipo=aberto["tipo"],
                             motivo_transbordo=motivo or "continuacao", resposta=resposta,
                             status="encaminhado_comercial" if aberto["tipo"] == "oportunidade" else "transbordo_humano")
            db.anexar_ao_chamado(ticket_id, texto or "(vazia)", prioridade)
            etapa("Continuidade", f"Cliente já tem o protocolo #{ticket_id} aberto: mensagem anexada a ele, "
                                  "sem abrir outro", "regra")
    elif resultado.get("status") == "respondido_ia" and protocolo_aberto:
        # a IA respondeu, mas há um atendente a caminho: ele precisa ver o que mais foi conversado
        db.anexar_ao_chamado(protocolo_aberto["id"], f"{texto} (respondido pela IA)", protocolo_aberto["prioridade"])
        etapa("Continuidade", f"Mensagem também anexada ao protocolo aberto #{protocolo_aberto['id']}", "regra")

    # mensagem do encaminhamento: acolhimento + pergunta pela IA; protocolo e prazo por regra
    conv_ticket = None
    if "_ticket" in resultado and motivo in SITUACOES and texto:
        conv_ticket = conversar(motivo, texto, nome, historico)

    resultado["tempo_ms"] = int((time.perf_counter() - t0) * 1000)
    resultado["motor"] = motor
    # registro
    atendimento_id = db.salvar_atendimento({
        **resultado, "canal": canal, "cliente_nome": nome, "cliente_telefone": telefone, "mensagem": texto or "(vazia)",
    })
    if "_ticket" in resultado:
        prioridade, rotulo, resumo, sugestao, setor, tipo, msg = resultado.pop("_ticket")
        ticket_id = db.criar_ticket(atendimento_id, prioridade, rotulo, resumo, sugestao, setor, tipo)
        if conv_ticket:
            fato = FATOS[motivo].format(t=ticket_id, prazo=PRAZO[prioridade])
            resultado["resposta"] = " ".join(filter(None, [conv_ticket[0], fato, conv_ticket[1]]))
            etapa("Mensagem ao cliente", "Acolhimento e pergunta escritos pela IA; protocolo e prazo pela regra", "ia")
        else:
            resultado["resposta"] = msg.format(t=ticket_id, nome=vocativo)
        nome_tipo = "Oportunidade comercial" if tipo == "oportunidade" else "Chamado"
        etapa(nome_tipo, f"{nome_tipo} #{ticket_id} → setor {setor} (prioridade {prioridade})", "regra")
        db.atualizar_resposta(atendimento_id, resultado["resposta"])
    etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")

    return {**resultado, "atendimento_id": atendimento_id, "ticket_id": ticket_id, "etapas": etapas}
