"""Motor de automação do atendimento.

Pipeline (cada etapa marcada como IA ou REGRA no trace 'etapas'):
  1. Validação de entrada ............ REGRA
  2. Classificação intenção/urgência .. IA (Gemini) com fallback por REGRA
  3. Regras de transbordo ............. REGRA (sempre rodam, a IA não consegue desligá-las)
  4. Busca na base de conhecimento .... REGRA (busca determinística por palavras-chave)
  5. Redação da resposta .............. IA, restrita aos trechos recuperados + validação
  6. Registro (SQLite) + ticket ....... REGRA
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

# ---------------------------------------------------------------- utilidades

def normalizar(txt: str) -> str:
    txt = unicodedata.normalize("NFKD", txt.lower())
    return "".join(ch for ch in txt if not unicodedata.combining(ch))


def _tem(txt_norm: str, termos: list[str]) -> list[str]:
    # Termos curtos (até 5 letras) exigem a palavra inteira: "conta" não pode casar com "contato".
    return [t for t in termos
            if re.search(r"\b" + re.escape(normalizar(t)) + (r"\b" if len(t) <= 5 else ""), txt_norm)]


# ------------------------------------------------------------- regras fixas
TERMOS_CRITICOS = ["cancelar", "cancelamento", "reembolso", "estorno", "estornar", "chargeback",
                   "dinheiro de volta", "devolucao do valor"]
TERMOS_JURIDICOS = ["procon", "advogado", "processo judicial", "processar", "justica", "reclame aqui", "denuncia"]
TERMOS_IRRITACAO = ["absurdo", "pessimo", "ridiculo", "vergonha", "lixo", "palhacada", "descaso",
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


# ------------------------------------------------------- 2. classificação
PROMPT_CLASSIFICACAO = """Você é um classificador de mensagens de clientes da Dino Tech, empresa de soluções de tecnologia,
infraestrutura de TI e suporte técnico para empresas.
Classifique a mensagem e responda APENAS com JSON:
{
  "categoria": um de %s,
  "urgencia": um de %s,
  "sentimento": um de %s,
  "resumo": "uma frase objetiva com o pedido do cliente",
  "dados_faltantes": "o que falta para atender, ou vazio"
}
Definições:
- duvida_comercial: a empresa, serviços, preços, orçamentos, planos, contratação, pagamento, prazos, contratos, negociação.
- suporte_tecnico: senha, acesso, abrir chamado, internet/rede lenta, sistema fora do ar, VPN, recuperar arquivo.
- reclamacao: cliente insatisfeito relatando problema/serviço ruim.
- cancelamento_reembolso: quer cancelar, reembolso, estorno.
- fora_escopo: nada a ver com a empresa ou seus produtos.
- ambigua: mensagem vaga/incompleta, impossível saber o que o cliente quer (ex.: "oi", "ajuda", "não funciona").
Urgência: critica = risco jurídico/financeiro ou operação do cliente parada; alta = cliente irritado ou bloqueado;
media = problema com contorno; baixa = dúvida informativa.""" % (CATEGORIAS, URGENCIAS, SENTIMENTOS)


def classificar_por_regras(texto: str) -> dict:
    n = normalizar(texto)
    irrit = sinais_de_irritacao(texto)
    hits = buscar_base(texto)
    palavras = re.findall(r"\w+", n)
    if _tem(n, TERMOS_CRITICOS):
        cat, urg = "cancelamento_reembolso", "critica"
    elif irrit:
        cat, urg = "reclamacao", "alta"
    elif _tem(n, TERMOS_FORA_ESCOPO):
        cat, urg = "fora_escopo", "baixa"
    elif hits:
        cat = hits[0]["categoria"] if hits[0]["categoria"] in CATEGORIAS else "duvida_comercial"
        urg = "media" if cat == "suporte_tecnico" else "baixa"
    elif len(palavras) <= 4:
        cat, urg = "ambigua", "baixa"
    else:
        cat, urg = "suporte_tecnico", "media"
    sent = "muito_negativo" if len(irrit) >= 2 else "negativo" if irrit else "neutro"
    return {"categoria": cat, "urgencia": urg, "sentimento": sent,
            "resumo": texto.strip()[:160], "dados_faltantes": ""}


def classificar(texto: str) -> tuple[dict, str]:
    r = llm.gerar_json(f"Mensagem do cliente:\n\"\"\"{texto}\"\"\"", PROMPT_CLASSIFICACAO)
    if r and r.get("categoria") in CATEGORIAS and r.get("urgencia") in URGENCIAS:
        if r.get("sentimento") not in SENTIMENTOS:
            r["sentimento"] = "neutro"
        return r, "gemini"
    return classificar_por_regras(texto), "regras"


# ------------------------------------------------------- 4. base de conhecimento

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
- Use SOMENTE as informações dos ARTIGOS fornecidos. Não invente preços, prazos, endereços ou procedimentos.
- Se os artigos não respondem à pergunta do cliente, retorne "coberto": false.
- Tom cordial, objetivo, até 4 frases, português do Brasil, sem markdown.
Responda APENAS com JSON: {"coberto": true|false, "resposta": "...", "fontes": ["<id do artigo usado>", ...]}"""


def redigir_resposta(texto: str, nome: str | None, artigos: list[dict]) -> tuple[dict, str]:
    contexto = "\n\n".join(f"[{a['id']}] {a['pergunta']}\n{a['conteudo']}" for a in artigos)
    r = llm.gerar_json(
        f"ARTIGOS:\n{contexto}\n\nCliente: {nome or 'cliente'}\nMensagem: \"\"\"{texto}\"\"\"",
        PROMPT_RESPOSTA,
    )
    ids_validos = {a["id"] for a in artigos}
    if r and isinstance(r.get("coberto"), bool) and isinstance(r.get("resposta"), str):
        fontes = [f for f in r.get("fontes", []) if f in ids_validos]
        # Guard-rail: resposta "coberta" sem citar fonte válida é tratada como não coberta.
        if r["coberto"] and not fontes:
            r["coberto"] = False
        r["fontes"] = fontes
        return r, "gemini"
    # Fallback sem IA: devolve o artigo da base literalmente (zero risco de alucinação).
    a = artigos[0]
    saud = f"Olá, {nome.split()[0]}! " if nome else "Olá! "
    return {"coberto": True, "resposta": f"{saud}{a['conteudo']}", "fontes": [a["id"]]}, "regras"


# ------------------------------------------------------- respostas fixas
MSG_TRANSBORDO = {
    "critica": "Entendi a importância do seu caso. Encaminhei agora para um especialista da nossa equipe (protocolo #{t}). Você terá retorno prioritário em até 1 hora útil.",
    "alta": "Sinto muito pelo transtorno. Seu caso foi encaminhado para um atendente humano (protocolo #{t}) e você terá retorno em até 4 horas.",
    "media": "Para te dar uma resposta precisa, encaminhei sua mensagem para nossa equipe (protocolo #{t}). Retornamos em até 8 horas úteis.",
    "baixa": "Para te dar uma resposta precisa, encaminhei sua mensagem para nossa equipe (protocolo #{t}). Retornamos em até 2 dias úteis.",
}  # prazos alinhados ao SLA publicado no FAQ (PRZ-02)
MSG_AMBIGUA = ("Olá! Quero te ajudar, mas preciso de um pouco mais de detalhe. 😊 Você precisa de: "
               "1) suporte técnico ou abrir um chamado, 2) conhecer nossos serviços, planos e orçamentos, ou "
               "3) ajuda com pagamentos e contratos? Pode descrever o que aconteceu.")
MSG_FORA_ESCOPO = ("Posso ajudar apenas com assuntos da Dino Tech: soluções de tecnologia, infraestrutura de TI, "
                   "suporte técnico, planos, contratos e pagamentos. Tem algo nesse sentido em que eu possa ajudar?")

MOTIVOS = {
    "cancelamento_reembolso": "Cancelamento/reembolso (regra fixa)",
    "risco_juridico": "Menção a Procon/jurídico (regra fixa)",
    "cliente_insatisfeito": "Alta insatisfação do cliente",
    "sem_cobertura_kb": "Assunto não coberto pela base",
}


# ------------------------------------------------------- pipeline principal

def processar_mensagem(texto: str, nome: str | None = None, telefone: str | None = None, canal: str = "whatsapp") -> dict:
    t0 = time.perf_counter()
    etapas: list[dict] = []
    texto = (texto or "").strip()

    def etapa(nome_etapa, detalhe, tipo):
        etapas.append({"etapa": nome_etapa, "detalhe": detalhe, "tipo": tipo})

    # 1. validação de entrada
    if len(re.findall(r"[a-zA-ZÀ-ÿ]", texto)) < 2:
        etapa("Validação", "Mensagem vazia ou sem texto legível", "regra")
        cls, motor = {"categoria": "ambigua", "urgencia": "baixa", "sentimento": "neutro", "resumo": "Mensagem vazia/ilegível"}, "regras"
    else:
        etapa("Validação", "Entrada válida", "regra")
        # 2. classificação
        cls, motor = classificar(texto)
        etapa("Classificação", f"{cls['categoria']} · urgência {cls['urgencia']} · sentimento {cls['sentimento']}",
              "ia" if motor == "gemini" else "regra")

    n = normalizar(texto)
    artigos = buscar_base(texto) if texto else []
    resultado = {"categoria": cls["categoria"], "urgencia": cls["urgencia"], "sentimento": cls["sentimento"],
                 "fontes": [], "motivo_transbordo": None}

    # 3. regras de transbordo (determinísticas, prevalecem sobre a IA)
    motivo = None
    juridico, critico, irrit = _tem(n, TERMOS_JURIDICOS), _tem(n, TERMOS_CRITICOS), sinais_de_irritacao(texto)
    if juridico:
        motivo, resultado["urgencia"], resultado["categoria"] = "risco_juridico", "critica", "reclamacao"
        etapa("Regra de transbordo", f"Termos jurídicos detectados: {', '.join(juridico)}", "regra")
    elif critico or cls["categoria"] == "cancelamento_reembolso":
        motivo, resultado["urgencia"] = "cancelamento_reembolso", "critica"
        resultado["categoria"] = "cancelamento_reembolso"
        etapa("Regra de transbordo", f"Cancelamento/reembolso: {', '.join(critico) or 'classificado pela IA'}", "regra")
    elif cls["sentimento"] == "muito_negativo" or len(irrit) >= 2 or cls["categoria"] == "reclamacao":
        motivo = "cliente_insatisfeito"
        if resultado["urgencia"] in ("baixa", "media"):
            resultado["urgencia"] = "alta"
        etapa("Regra de transbordo", f"Insatisfação alta: {', '.join(irrit) or 'sentimento muito negativo'}", "regra")

    if motivo is None and cls["categoria"] == "ambigua":
        etapa("Resposta", "Mensagem ambígua → pedido de esclarecimento (sem chamado)", "regra")
        resultado.update(status="aguardando_cliente", resposta=MSG_AMBIGUA)
    elif motivo is None and cls["categoria"] == "fora_escopo":
        etapa("Resposta", "Fora de escopo → resposta padrão (sem IA)", "regra")
        resultado.update(status="fora_escopo", resposta=MSG_FORA_ESCOPO)
    elif motivo is None:
        # 4. base de conhecimento
        if not artigos:
            motivo = "sem_cobertura_kb"
            etapa("Base de conhecimento", "Nenhum artigo relevante encontrado", "regra")
        else:
            etapa("Base de conhecimento", "Artigos: " + ", ".join(a["id"] for a in artigos), "regra")
            # 5. redação
            r, motor_r = redigir_resposta(texto, nome, artigos)
            if r["coberto"]:
                etapa("Resposta", f"Resposta gerada citando {', '.join(r['fontes'])}", "ia" if motor_r == "gemini" else "regra")
                resultado.update(status="respondido_ia", resposta=r["resposta"], fontes=r["fontes"])
                motor = motor_r if motor == "regras" else motor
            else:
                motivo = "sem_cobertura_kb"
                etapa("Validação da resposta", "IA indicou que os artigos não cobrem a pergunta", "ia")

    # 3b. transbordo: não responde automaticamente → abre ticket
    ticket_id = None
    if motivo:
        resultado["motivo_transbordo"] = motivo
        resultado["status"] = "transbordo_humano"
        sugestao = artigos[0]["conteudo"] if artigos else None
        resumo = (f"Cliente: {nome or 'não informado'} ({telefone or 's/ telefone'})\n"
                  f"Pedido: {cls.get('resumo') or texto[:160]}\n"
                  f"Categoria: {resultado['categoria']} | Urgência: {resultado['urgencia']} | Sentimento: {resultado['sentimento']}\n"
                  f"Motivo do transbordo: {MOTIVOS[motivo]}")
        if cls.get("dados_faltantes"):
            resumo += f"\nDados faltantes: {cls['dados_faltantes']}"
        resultado["_ticket"] = (resultado["urgencia"], MOTIVOS[motivo], resumo, sugestao)

    resultado["tempo_ms"] = int((time.perf_counter() - t0) * 1000)
    resultado["motor"] = motor
    # 6. registro
    atendimento_id = db.salvar_atendimento({
        **resultado, "canal": canal, "cliente_nome": nome, "cliente_telefone": telefone, "mensagem": texto or "(vazia)",
    })
    if "_ticket" in resultado:
        prioridade, mot, resumo, sugestao = resultado.pop("_ticket")
        ticket_id = db.criar_ticket(atendimento_id, prioridade, mot, resumo, sugestao)
        resultado["resposta"] = MSG_TRANSBORDO[prioridade].format(t=ticket_id)
        etapa("Chamado", f"Chamado #{ticket_id} aberto para atendimento humano (prioridade {prioridade})", "regra")
        # a mensagem enviada ao cliente é fixa; registramos para o histórico
        with db._conn() as c:
            c.execute("UPDATE atendimentos SET resposta=? WHERE id=?", (resultado["resposta"], atendimento_id))
    etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")

    return {**resultado, "atendimento_id": atendimento_id, "ticket_id": ticket_id, "etapas": etapas}
