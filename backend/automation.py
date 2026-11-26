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
ENCAMINHAMENTOS_IA = ["nenhum", "negociacao", "orcamento", "agendamento", "financeiro", "contrato"]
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
TERMOS_IRRITACAO = ["absurdo", "pessimo", "pessima", "ridiculo", "vergonha", "lixo", "palhacada", "descaso",
                    "inaceitavel", "horrivel", "nunca mais", "to cansado", "estou cansado", "revoltado",
                    "incompetente", "porcaria", "raiva", "indignado"]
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
- agendamento: o cliente quer FALAR com um vendedor ou AGENDAR uma reunião.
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


def classificar(texto: str) -> tuple[dict, str]:
    r = llm.gerar_json(f"Mensagem do cliente:\n\"\"\"{texto}\"\"\"", PROMPT_CLASSIFICACAO)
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
6. Tom cordial e objetivo, até 4 frases, português do Brasil, sem markdown.
7. "confianca": número de 0 a 1 indicando o quanto os artigos respondem COMPLETAMENTE à pergunta
   (1 = resposta direta no artigo; abaixo de 0.7 = resposta parcial ou incerta).
Responda APENAS com JSON: {"coberto": true|false, "confianca": 0.0, "resposta": "...", "fontes": ["<id do artigo usado>", ...]}"""


def redigir_resposta(texto: str, nome: str | None, artigos: list[dict]) -> tuple[dict, str]:
    contexto = "\n\n".join(f"[{a['id']}] {a['pergunta']}\n{a['conteudo']}" for a in artigos)
    r = llm.gerar_json(
        f"ARTIGOS:\n{contexto}\n\nCliente: {nome or 'cliente'}\nMensagem: \"\"\"{texto}\"\"\"",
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
    # Reserva sem IA: devolve o artigo literalmente (zero risco de alucinação).
    a = artigos[0]
    saud = f"Olá, {nome.split()[0]}! " if nome else "Olá! "
    return {"coberto": True, "confianca": 1.0, "resposta": f"{saud}{a['conteudo']}", "fontes": [a["id"]]}, "regras"


# ------------------------------------------------------- respostas e destinos fixos
MSG_TRANSBORDO = {
    "critica": "Entendi a importância do seu caso. Encaminhei agora para um especialista da nossa equipe (protocolo #{t}). Você terá retorno prioritário em até 1 hora.",
    "alta": "Sinto muito pelo transtorno. Seu caso foi encaminhado para um atendente humano (protocolo #{t}) e você terá retorno em até 4 horas.",
    "media": "Para te dar uma resposta precisa, encaminhei sua mensagem para nossa equipe (protocolo #{t}). Retornamos em até 8 horas úteis.",
    "baixa": "Para te dar uma resposta precisa, encaminhei sua mensagem para nossa equipe (protocolo #{t}). Retornamos em até 2 dias úteis.",
}  # prazos alinhados ao SLA publicado no FAQ (PRZ-02)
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
                   "Sinto muito pelo transtorno. Encaminhei seu caso para o nosso time financeiro (protocolo #{t}), "
                   "que vai analisar a cobrança e retornar em até 4 horas."),
    "cancelamento_reembolso": ("comercial", "chamado", "alta", "Cancelamento/reembolso",
                               "Recebi sua solicitação. Cancelamentos e reembolsos são analisados pela nossa equipe, "
                               "que vai entrar em contato em até 4 horas (protocolo #{t})."),
    "contrato": ("comercial", "chamado", "alta", "Questão contratual",
                 "Alterações e dúvidas sobre cláusulas do contrato são tratadas pela nossa equipe comercial. "
                 "Encaminhei seu caso (protocolo #{t}) e retornamos em até 4 horas."),
    "cliente_insatisfeito": (None, "chamado", "alta", "Alta insatisfação do cliente", None),
    "negociacao": ("comercial", "oportunidade", "alta", "Negociação de valores/condições",
                   "Condições comerciais e descontos especiais são definidos pelo nosso time de vendas. "
                   "Encaminhei seu pedido a um consultor (protocolo #{t}), que retorna com prioridade em até 4 horas."),
    "orcamento": ("comercial", "oportunidade", "media", "Pedido de orçamento/contratação",
                  "Que ótimo! Registrei seu interesse e um consultor comercial vai entrar em contato em até 1 dia útil "
                  "para entender sua necessidade e enviar a proposta (protocolo #{t})."),
    "agendamento": ("comercial", "oportunidade", "media", "Pedido para falar com vendedor",
                    "Combinado! Um consultor comercial vai entrar em contato em até 1 dia útil para agendar "
                    "a conversa (protocolo #{t})."),
    "sem_cobertura_kb": (None, "chamado", None, "Assunto não coberto pelo FAQ", None),
    "baixa_confianca": (None, "chamado", None, "Baixa confiança na resposta da IA", None),
}
SETOR_POR_CATEGORIA = {"duvida_comercial": "comercial", "suporte_tecnico": "suporte"}
ORDEM_URGENCIA = {u: i for i, u in enumerate(URGENCIAS)}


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
        ("negociacao", _tem(n, TERMOS_NEGOCIACAO), ia == "negociacao"),
        ("orcamento", _tem(n, TERMOS_ORCAMENTO), ia == "orcamento"),
        ("agendamento", _tem(n, TERMOS_AGENDAMENTO), ia == "agendamento"),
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
    if len(re.findall(r"[a-zA-ZÀ-ÿ]", texto)) < 2:
        etapa("Validação", "Mensagem vazia ou sem texto legível", "regra")
        cls, motor = {"categoria": "ambigua", "urgencia": "baixa", "sentimento": "neutro",
                      "encaminhamento": "nenhum", "resumo": "Mensagem vazia/ilegível"}, "regras"
    else:
        etapa("Validação", "Entrada válida", "regra")
        # 2. classificação
        cls, motor = classificar(texto)
        extra = f" · encaminhamento {cls['encaminhamento']}" if cls.get("encaminhamento", "nenhum") != "nenhum" else ""
        etapa("Classificação", f"{cls['categoria']} · urgência {cls['urgencia']} · sentimento {cls['sentimento']}{extra}",
              "ia" if motor == "gemini" else "regra")

    n = normalizar(texto)
    artigos = buscar_base(texto) if texto else []
    resultado = {"categoria": cls["categoria"], "urgencia": cls["urgencia"], "sentimento": cls["sentimento"],
                 "fontes": [], "motivo_transbordo": None, "setor": None, "tipo": None}

    # 3. regras de encaminhamento (determinísticas, prevalecem sobre a IA)
    motivo, porque = regra_de_encaminhamento(n, texto, cls) if texto else (None, "")
    if motivo:
        etapa("Regra de encaminhamento", f"{DESTINOS[motivo][3]} ({porque})", "regra")
        if motivo == "cancelamento_reembolso":
            resultado["categoria"] = "cancelamento_reembolso"
        elif motivo in ("risco_juridico", "cliente_insatisfeito", "financeiro"):
            resultado["categoria"] = "reclamacao"
        elif motivo in ("negociacao", "orcamento", "agendamento", "contrato") and resultado["categoria"] in ("ambigua", "fora_escopo"):
            resultado["categoria"] = "duvida_comercial"
    elif cls["categoria"] == "ambigua":
        etapa("Resposta", "Mensagem ambígua → pedido de esclarecimento (sem chamado)", "regra")
        resultado.update(status="aguardando_cliente", resposta=MSG_AMBIGUA)
    elif cls["categoria"] == "fora_escopo":
        etapa("Resposta", "Fora do escopo → informa que precisa de atendimento especializado", "regra")
        resultado.update(status="fora_escopo", resposta=MSG_FORA_ESCOPO)
    elif not artigos:
        # 4. FAQ sem resultado: informação inexistente → não inventar
        motivo = "sem_cobertura_kb"
        etapa("Busca no FAQ", "Nenhum artigo relevante encontrado", "regra")
    else:
        etapa("Busca no FAQ", "Artigos: " + ", ".join(a["id"] for a in artigos), "regra")
        # 5. redação
        r, motor_r = redigir_resposta(texto, nome, artigos)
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

    resultado["tempo_ms"] = int((time.perf_counter() - t0) * 1000)
    resultado["motor"] = motor
    # registro
    ticket_id = None
    atendimento_id = db.salvar_atendimento({
        **resultado, "canal": canal, "cliente_nome": nome, "cliente_telefone": telefone, "mensagem": texto or "(vazia)",
    })
    if "_ticket" in resultado:
        prioridade, rotulo, resumo, sugestao, setor, tipo, msg = resultado.pop("_ticket")
        ticket_id = db.criar_ticket(atendimento_id, prioridade, rotulo, resumo, sugestao, setor, tipo)
        resultado["resposta"] = msg.format(t=ticket_id)
        nome_tipo = "Oportunidade comercial" if tipo == "oportunidade" else "Chamado"
        etapa(nome_tipo, f"{nome_tipo} #{ticket_id} → setor {setor} (prioridade {prioridade})", "regra")
        db.atualizar_resposta(atendimento_id, resultado["resposta"])
    etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")

    return {**resultado, "atendimento_id": atendimento_id, "ticket_id": ticket_id, "etapas": etapas}
