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
                     "negociar o atraso", "negociar a divida", "negociar minha divida", "divida",
                     "contestar", "contestacao", "cobranca que nao reconheco", "cobranca estranha"]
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
                    "preciso de um orcamento", "quero solicitar um orcamento", "quero pedir um orcamento",
                    "gostaria de um orcamento", "me manda uma proposta", "me envie uma proposta",
                    "enviar uma proposta", "quero uma proposta", "receber uma proposta", "fazer uma cotacao",
                    "quero uma cotacao", "quero fechar", "vamos fechar"]
TERMOS_AGENDAMENTO = ["falar com um vendedor", "falar com vendedor", "falar com o vendedor", "falar com o comercial",
                      "falar com comercial", "falar com um consultor", "falar com consultor", "falar com o consultor",
                      "agendar uma reuniao", "agendar reuniao", "marcar uma reuniao", "marcar reuniao",
                      "agendar uma visita", "marcar uma visita", "agendar uma apresentacao",
                      "agendar uma demonstracao", "me liga", "me ligue", "me ligar", "entrem em contato comigo",
                      "entre em contato comigo", "vendedor", "consultor comercial", "departamento comercial",
                      "setor comercial", "time comercial", "equipe comercial", "area comercial", "area de vendas"]
TERMOS_TECNICO = ["falar com um tecnico", "falar com o tecnico", "falar com tecnico", "quero um tecnico",
                  "preciso de um tecnico", "mandar um tecnico", "manda um tecnico", "falar com o suporte",
                  "falar com suporte"]
TERMOS_URGENCIA = ["urgente", "urgencia", "afetando toda", "toda a empresa", "todos os usuarios", "ninguem consegue",
                   "empresa parada", "operacao parada", "tudo parado", "caiu tudo", "parou tudo"]
# pedidos de valor/prazo exato ou garantido: dependem do cenário do cliente, o bot não pode confirmar
TERMOS_COMPROMISSO = ["valor exato", "preco exato", "valor fechado", "custo exato", "valor final", "prazo garantido",
                      "prazo exato", "garantia de prazo", "garantem o prazo", "garantir o prazo"]
TERMOS_ESCALONAMENTO = ["falar com um responsavel", "falar com o responsavel", "falar com responsavel",
                        "quero um responsavel", "chama um responsavel", "gerente", "supervisor", "supervisora",
                        "coordenador", "coordenadora", "seu chefe", "falar com o dono", "diretor"]
TERMOS_HUMANO = ["atendente", "atendentes", "algum humano", "falar com uma pessoa",
                 "falar com alguem", "falar com um humano", "falar com humano", "atendente humano",
                 "atendimento humano", "pessoa de verdade", "quero um atendente", "chama um atendente",
                 "me transfere", "transferir para um atendente", "robo"]
TERMOS_IRRITACAO = ["absurdo", "pessimo", "pessima", "ridiculo", "vergonha", "lixo", "palhacada", "descaso",
                    "inaceitavel", "horrivel", "nunca mais", "to cansado", "estou cansado", "revoltado",
                    "incompetente", "porcaria", "raiva", "indignado", "insatisfeito", "insatisfeita",
                    "insatisfacao", "nao estou satisfeito", "nao estou satisfeita", "nao fiquei satisfeito",
                    "nao fiquei satisfeita", "nada satisfeito", "nada satisfeita", "ninguem resolve", "ninguem resolveu", "nao resolvem", "continua sem solucao",
                    "sem solucao", "nao sabem trabalhar", "perdendo dinheiro", "varias vezes", "de novo esse",
                    "cansado de esperar", "cansada de esperar", "registrar uma reclamacao", "fazer uma reclamacao",
                    "quero reclamar", "abrir uma reclamacao", "se voces nao resolverem", "se nao resolverem",
                    "decepcionado", "decepcionada", "frustrado", "frustrada",
                    "porra", "merda", "caralho", "droga", "que saco", "inferno", "bosta",
                    "nao quero mais continuar", "nao quero mais saber", "chega de", "cansei",
                    "dificuldade de falar", "dificuldade para falar", "muita dificuldade", "nao consigo falar com",
                    "ninguem atende", "ninguem me atende", "ninguem responde", "ninguem me responde",
                    "esperando ha", "to esperando", "estou esperando", "demora demais", "demorando demais"]
# Elogio ("Vocês são ótimos, excelente empresa"): agradece e registra, sem abrir chamado.
TERMOS_ELOGIO = ["otimo", "otimos", "otima", "otimas", "excelente", "excelentes", "parabens", "muito bom", "muito boa",
                 "muito bons", "adorei", "amei", "gostei", "maravilhoso", "maravilhosa", "maravilhosos", "incrivel",
                 "incriveis", "sensacional", "nota 10", "nota dez", "recomendo", "melhor empresa", "show de bola",
                 "top demais", "satisfeito", "satisfeita", "elogiar", "elogio", "agradecer", "muito obrigado",
                 "muito obrigada", "bom atendimento", "otimo atendimento", "atendimento excelente", "fantastico",
                 "fantasticos", "eficiente", "eficientes", "atenciosos", "atencioso", "atenciosa", "rapidos"]
RE_NEGA_ELOGIO = re.compile(r"\b(nao|nada|nem|nunca|menos|mas|porem|so que|pena)\b")
MSG_ELOGIO = ("Muito obrigado pelo elogio{nome}! 😊 Ficamos muito felizes em saber disso, e vou registrar seu "
              "feedback para a nossa equipe. Posso te ajudar com mais alguma coisa?")


def eh_elogio(n: str) -> bool:
    """Mensagem que só elogia: tem termo de elogio, não pergunta, não traz problema nem pedido."""
    if not _tem(n, TERMOS_ELOGIO) or "?" in n or RE_NEGA_ELOGIO.search(n):
        return False
    outros = (TERMOS_IRRITACAO + TERMOS_JURIDICOS + TERMOS_FINANCEIRO + TERMOS_CANCELAMENTO + TERMOS_CONTRATO
              + TERMOS_HUMANO + TERMOS_ESCALONAMENTO + TERMOS_URGENCIA + TERMOS_NEGOCIACAO + TERMOS_ORCAMENTO
              + TERMOS_AGENDAMENTO + TERMOS_TECNICO + SINTOMAS)
    return not _tem(n, [t for t in outros if t not in ("insatisfeito", "insatisfeita")]) and "insatisf" not in n


RE_SAUDACAO = re.compile(r"(oi+e?|ola|opa|e ai|eai|bom dia|boa tarde|boa noite|hello|hey)"
                         r"(,? (tudo bem|tudo bom|td bem|como vai))?|tudo bem|tudo bom")
TERMOS_FORA_ESCOPO = ["previsao do tempo", "futebol", "receita de", "piada", "capital da", "filme",
                      "horoscopo", "jogo do", "eleicao", "loteria", "consultoria juridica", "assessoria juridica",
                      "contabilidade", "consultoria contabil"]

# Mensagem vaga: sem nenhuma palavra específica ("Quero contratar.", "Quanto custa?", "Preciso de ajuda.").
PALAVRAS_GENERICAS = {
    "oi", "ola", "bom", "dia", "boa", "tarde", "noite", "por", "favor", "quero", "queria", "preciso", "gostaria",
    "ajuda", "ajudar", "falar", "alguem", "contratar", "contratacao", "servico", "servicos", "aquele", "aquela",
    "daquele", "daquela", "isso", "isto", "esse", "essa", "resolver", "resolve", "conseguem", "consegue", "problema",
    "problemas", "solicitacao", "solicitar", "fazer", "acontecendo", "aconteceu", "novamente", "funciona",
    "funcionando", "sistema", "rede", "custa", "quanto", "valor", "preco", "coisa", "oferecem", "oferece", "voces",
    "voce", "nao", "esta", "estou", "meu", "minha", "com", "uma", "que", "aqui", "agora", "tem", "ter", "pra", "para",
    "algo", "nada", "tudo", "mesmo", "outra", "vez", "ainda", "sim", "ok", "pode", "podem", "posso", "seria",
    "saber", "fazem", "faz", "sobre", "seu", "sua", "seus", "suas", "meus", "minhas",
    "poderia", "poderiam", "direcionar", "direciona", "encaminhar", "encaminha", "transferir", "transfere", "setor",
    # equipamento sem sintoma ("Preciso de ajuda com meu computador.") → falta dizer o que está acontecendo
    "computador", "computadores", "notebook", "notebooks", "pc", "maquina", "impressora", "impressoras",
    "equipamento", "equipamentos", "celular",
}
DISPOSITIVOS = {"computador": "ele", "computadores": "eles", "notebook": "ele", "notebooks": "eles", "pc": "ele",
                "maquina": "ela", "impressora": "ela", "impressoras": "elas", "equipamento": "ele",
                "equipamentos": "eles", "celular": "ele"}


def mensagem_vaga(texto: str) -> bool:
    n = normalizar(texto)
    if n.strip().startswith(("como ", "qual ", "quais ", "onde ", "quando ")):
        return False  # perguntas de "como/qual/onde" já trazem um assunto ("Como faço para contratar?")
    return not [p for p in re.findall(r"\w+", n) if len(p) >= 3 and p not in PALAVRAS_GENERICAS]


# Compra/venda de aparelhos: a Dino Tech presta serviços, não é loja de eletrônicos.
PRODUTOS = ["celular", "celulares", "smartphone", "iphone", "computador", "computadores", "notebook", "notebooks",
            "pc", "tablet", "impressora", "impressoras", "monitor", "monitores", "mouse", "teclado", "tv", "televisao",
            "eletronico", "eletronicos", "equipamento", "equipamentos", "peca", "pecas", "fone", "carregador",
            "roteador", "aparelho", "aparelhos"]
RE_COMPRA = re.compile(r"\b(vendem|vende|vender|venda de|vendas de|comprar|compro|comprei|loja|revendem|"
                       r"quanto custa (um|uma|o|a)|preco (do|da|de um|de uma)|valor (do|da|de um|de uma))\b")


def produto_a_venda(n: str) -> str | None:
    """Se a mensagem é sobre comprar/vender um aparelho, devolve qual (ex.: 'celular')."""
    if not RE_COMPRA.search(n):
        return None
    return next((p for p in PRODUTOS if re.search(rf"\b{p}\b", n)), None)


# Aparelhos que não são de TI ("meu fogão não funciona"): a Dino Tech não faz esse conserto → fora do escopo
ITENS_FORA_TI = {"fogao": "fogão", "geladeira": "geladeira", "freezer": "freezer", "micro ?-?ondas": "micro-ondas",
                 "maquina de lavar": "máquina de lavar", "lava ?-?loucas": "lava-louças", "lavadora": "lavadora",
                 "secadora": "secadora", "forno": "forno", "cooktop": "cooktop", "liquidificador": "liquidificador",
                 "batedeira": "batedeira", "cafeteira": "cafeteira", "ventilador": "ventilador",
                 "aspirador": "aspirador", "chuveiro": "chuveiro", "ferro de passar": "ferro de passar",
                 "air ?fryer": "air fryer", "eletrodomesticos?": "eletrodoméstico", "carro": "carro",
                 "moto": "moto", "bicicleta": "bicicleta"}
MSG_NAO_ATENDEMOS = ("Entendi{nome}! A Dino Tech não faz conserto de {item} nem de outros eletrodomésticos: nosso "
                     "trabalho é com serviços de tecnologia para empresas, em três linhas: soluções de tecnologia "
                     "(sistemas web sob medida, automação de processos, integrações e consultoria), infraestrutura de "
                     "TI (redes, servidores, nuvem, cópias de segurança e proteção) e suporte técnico (atendimento "
                     "remoto e presencial, manutenção preventiva e gestão de computadores). Para o {item}, o ideal é "
                     "procurar a assistência técnica do fabricante. Posso te ajudar com algum desses serviços?")


def item_fora_de_ti(n: str) -> str | None:
    """Se a mensagem fala de um aparelho que não é de TI (fogão, geladeira...), devolve o nome dele."""
    return next((nome for padrao, nome in ITENS_FORA_TI.items() if re.search(rf"\b{padrao}\b", n)), None)


def nome_do_produto(p: str) -> str:
    """Forma plural para a frase "não vende celulares" (com acento quando precisa)."""
    plurais = {"celular": "celulares", "computador": "computadores", "notebook": "notebooks", "pc": "computadores",
               "smartphone": "smartphones", "iphone": "celulares", "tablet": "tablets", "impressora": "impressoras",
               "monitor": "monitores", "teclado": "teclados", "tv": "TVs", "televisao": "televisões",
               "eletronico": "eletrônicos", "eletronicos": "eletrônicos", "equipamento": "equipamentos",
               "peca": "peças", "pecas": "peças", "fone": "fones", "carregador": "carregadores",
               "roteador": "roteadores", "aparelho": "aparelhos", "mouse": "mouses"}
    return plurais.get(p, p)


MSG_NAO_VENDEMOS = ("Boa pergunta{nome}! A Dino Tech não vende {produto} nem outros equipamentos: não somos uma loja "
                    "de eletrônicos. Nosso trabalho é com serviços de tecnologia para empresas, em três linhas: "
                    "soluções de tecnologia (sistemas web sob medida, automação de processos, integrações e "
                    "consultoria), infraestrutura de TI (redes, servidores, nuvem, cópias de segurança e proteção) e "
                    "suporte técnico (atendimento remoto e presencial, manutenção preventiva e gestão de "
                    "computadores). Posso te ajudar com algum desses serviços?")


# Sintoma de problema técnico: com ele, a mensagem já diz o que acontece (não precisa perguntar de novo).
SINTOMAS = ["nao liga", "nao ligou", "nao inicia", "desliga sozinho", "reiniciando", "travando", "trava", "travou",
            "lento", "lenta", "erro", "tela azul", "tela preta", "tela quebrada", "quebrou", "quebrado", "quebrada",
            "nao carrega", "bateria", "esquentando", "superaquecendo", "barulho", "virus", "sem internet",
            "nao conecta", "nao imprime", "atolando", "sem som", "nao abre"]


def problema_com_sintoma(n: str) -> bool:
    """Aparelho + sintoma ("meu celular não liga", "a impressora não imprime")."""
    return any(re.search(rf"\b{d}\b", n) for d in DISPOSITIVOS) and bool(_tem(n, SINTOMAS))


def categoria_provavel(n: str) -> str:
    """Intenção provável de uma mensagem vaga (o bot ainda pede esclarecimento, mas registra a categoria)."""
    if any(re.search(rf"\b{d}\b", n) for d in DISPOSITIVOS) or _tem(
            n, ["problema", "funciona", "sistema", "rede", "erro", "travando", "lento", "suporte"]):
        return "suporte_tecnico"
    if _tem(n, ["contratar", "contratacao", "servico", "servicos", "custa", "preco", "valor", "valores", "quanto",
                "orcamento", "plano", "planos"]):
        return "duvida_comercial"
    return "ambigua"


def esclarecimento(n: str, vocativo: str) -> str | None:
    """Pergunta de esclarecimento pronta para os tipos mais comuns de mensagem vaga."""
    dispositivo = next((d for d in DISPOSITIVOS if re.search(rf"\b{d}\b", n)), None)
    if dispositivo:  # suporte técnico sem sintoma
        nome_disp = "máquina" if dispositivo == "maquina" else dispositivo
        ele = DISPOSITIVOS[dispositivo]
        plural = ele.endswith("s")
        return (f"Claro{vocativo}! Podemos ajudar. Você poderia explicar melhor o que está acontecendo com "
                f"{'seus' if plural and ele == 'eles' else 'suas' if plural else 'sua' if ele == 'ela' else 'seu'} "
                f"{nome_disp}? Por exemplo, {ele} não {'ligam' if plural else 'liga'}, "
                f"{'estão lent' if plural else 'está lent'}{'a' if ele.startswith('ela') else 'o'}{'s' if plural else ''} "
                f"ou {'apresentam' if plural else 'apresenta'} alguma mensagem de erro?")
    if _tem(n, ["contratar", "contratacao", "servico", "servicos", "daquele"]):
        # serviço não especificado: pergunta qual, sem citar preços
        return f"Será um prazer ajudar{vocativo}! {MENU_SERVICOS}"
    if _tem(n, ["custa", "preco", "valor", "valores", "quanto"]):
        return (f"Posso te ajudar com valores{vocativo}! Você quer saber dos planos de suporte (por usuário), "
                "do atendimento avulso ou de um projeto específico?")
    if _tem(n, ["falar", "alguem", "atendente", "solicitacao", "solicitar", "direcionar", "direciona",
                "encaminhar", "encaminha", "transferir", "transfere", "setor"]):
        return (f"Claro{vocativo}! Para te direcionar para a pessoa certa, me conta o assunto: é suporte técnico, "
                "comercial ou financeiro?")
    if _tem(n, ["problema", "funciona", "sistema", "rede", "acontecendo", "novamente", "resolver", "erro"]):
        return (f"Vamos resolver isso{vocativo}. Me conta: o que exatamente está acontecendo, desde quando e se "
                "afeta só você ou mais pessoas da empresa?")
    return None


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
   Se o cliente pede um detalhe que o artigo NÃO traz (ex.: endereço completo, número de funcionários, atendimento
   no fim de semana, unidades em outros estados, um serviço que não aparece na lista), retorne "coberto": false,
   mesmo que o artigo fale de um assunto parecido.
2. Preços e descontos: cite apenas valores que aparecem nos artigos, exatamente como estão. Nunca calcule totais
   nem crie valores, descontos ou condições.
3. Não negocie e não ofereça condições especiais.
4. Contratos: não interprete cláusulas nem prometa alterações; apenas repita o que o artigo diz.
5. Dados pessoais: nunca peça CPF, senha, dados de cartão ou bancários. Peça só o mínimo necessário.
6. Tom cordial, próximo e objetivo, como um bom atendente de WhatsApp: até 4 frases, português do Brasil, sem markdown.
   Responda direto ao que foi perguntado (não repita o artigo inteiro). Cumprimente pelo primeiro nome só na
   primeira mensagem da conversa; depois, não repita saudações. Use a conversa anterior apenas como contexto.
   Termine com UMA pergunta curta e natural que mantenha a conversa (ex.: se ficou alguma dúvida, ou um próximo
   passo útil ligado ao assunto, como conhecer um plano ou falar com um consultor).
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
    fracao, casou = cobertura(texto, a)
    if fracao <= 0.5 and casou < 2:  # ex.: "aplicativos para celular" só casa "desenvolv" com o artigo de sistemas
        # o artigo é de um assunto parecido, mas não responde ao que foi perguntado (ex.: "aplicativos para celular")
        return {"coberto": False, "confianca": 0.0, "resposta": "", "fontes": []}, "regras"
    saud = "" if historico else (f"Olá, {nome.split()[0]}! " if nome else "Olá! ")
    # pergunta igual à do FAQ (ex.: escolha num menu) → artigo inteiro; senão, só o trecho que responde
    igual = normalizar(texto).strip(" ?.!") == normalizar(a["pergunta"]).strip(" ?.!")
    return {"coberto": True, "confianca": 1.0,
            "resposta": f"{saud}{a['conteudo'] if igual else trecho_relevante(texto, a['conteudo'])}{FECHO}",
            "fontes": [a["id"]]}, "regras"


FECHO = " Ficou alguma dúvida? Posso te ajudar com mais alguma coisa?"  # fecho das respostas sem IA
PALAVRAS_VAZIAS = {"qual", "quais", "como", "voces", "voce", "para", "pelo", "pela", "sobre", "tenho", "minha",
                   "meu", "isso", "esse", "essa", "quero", "gostaria", "muito", "desde", "quanto", "quando", "onde",
                   "ainda", "fazer", "faz", "tem", "posso", "pode", "preciso", "fazem", "faco", "oferecem",
                   "oferece", "consigo", "dino", "tech", "aqui", "esta", "estou", "agora", "seus", "suas", "nosso",
                   "nossa",
                   # cortesia / verbos de pedido: "gostaria de saber", "poderia me dizer", "queria conhecer"
                   "saber", "queria", "poderia", "poderiam", "pode", "dizer", "informar", "informe", "explicar",
                   "conhecer", "entender", "perguntar", "tirar", "duvida", "duvidas", "favor", "obrigado",
                   "obrigada", "bom", "boa", "tarde", "noite", "tudo", "bem", "ainda", "sobre", "respeito",
                   "empresa", "voce"}


def cobertura(pergunta: str, artigo: dict) -> tuple[float, int]:
    """(fração, quantidade) das palavras importantes da pergunta que aparecem no artigo
    (texto, pergunta ou palavras-chave)."""
    radicais = {p[:4] for p in re.findall(r"\w{4,}", normalizar(pergunta)) if p not in PALAVRAS_VAZIAS}
    if not radicais:
        return 1.0, 0
    base = normalizar(" ".join([artigo["conteudo"], artigo["pergunta"], " ".join(artigo["palavras_chave"])]))
    casou = sum(r in base for r in radicais)
    return casou / len(radicais), casou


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
# As mensagens ao cliente NÃO prometem prazo: informam que o atendimento está sendo transferido e o protocolo.
# A prioridade (crítica/alta/média/baixa) continua definindo a ordem da fila para a equipe.
PRAZO = {"critica": "", "alta": "", "media": "", "baixa": ""}  # mantido por compatibilidade; não aparece ao cliente
MSG_TRANSBORDO = {
    "critica": "Entendi a importância do seu caso{nome}. Vou te transferir agora para um dos nossos atendentes, "
               "com prioridade (protocolo {t}).",
    "alta": "Sinto muito pelo transtorno{nome}. Vou te transferir para um dos nossos atendentes (protocolo {t}).",
    "media": "Obrigado pela mensagem{nome}! Vou te transferir para um dos nossos atendentes, que vai te ajudar "
             "com isso (protocolo {t}).",
    "baixa": "Obrigado pela mensagem{nome}! Vou te transferir para um dos nossos atendentes, que vai te ajudar "
             "com isso (protocolo {t}).",
}
# ------------------------------------------------------- menus oferecidos pelo bot
RESPOSTA_MENU = {
    "suporte": ("Certo{nome}! Me conta o que está acontecendo: é com internet ou rede, acesso e senha, algum "
                "sistema ou equipamento? E desde quando?"),
    "financeiro": ("Certo{nome}! Sobre pagamentos e contratos, posso te ajudar com formas de pagamento, nota fiscal "
                   "e fatura, pagamento em atraso, fidelidade ou cancelamento. O que você precisa?"),
}
OPCOES_MENU = [  # menu de assuntos: (opção, padrão aceito como resposta)
    ("suporte", r"(opcao )?(1|um|suporte( tecnico)?|tecnico|problema tecnico)"),
    ("servicos", r"(opcao )?(2|dois|comercial|servicos?|planos?|orcamentos?|vendas|precos?)"),
    ("financeiro", r"(opcao )?(3|tres|financeiro|pagamentos?|contratos?|fatura|cobranca)"),
]
# menu "qual serviço você gostaria de contratar?" → a escolha vira uma pergunta que o FAQ responde
OPCOES_SERVICO = [  # mesma ordem das três linhas de atuação (FAQ SRV-01)
    ("Como funciona o orçamento de projetos?",
     r"(opcao )?(1|um|solucoes?( de tecnologia)?|desenvolvimento( de sistemas?)?|sistemas?( web)?( sob medida)?|"
     r"software|automacao( de processos)?|integracao|integracoes|consultoria)"),
    ("Como funciona o orçamento de projetos?",
     r"(opcao )?(2|dois|infra(estrutura)?( de ti)?|redes?|servidor(es)?|nuvem|cloud|backup|copias? de seguranca)"),
    ("Quanto custam os planos de suporte?",
     r"(opcao )?(3|tres|suporte( tecnico)?( gerenciado)?|tecnico|help ?desk|manutencao( preventiva)?)"),
]
MENU_SERVICOS = ("Qual serviço da Dino Tech você gostaria de contratar: "
                 "1) Soluções de tecnologia (sistemas web sob medida, automação de processos, integrações e "
                 "consultoria); 2) Infraestrutura de TI (redes, servidores, nuvem, cópias de segurança e proteção); "
                 "ou 3) Suporte técnico (atendimento remoto e presencial, manutenção preventiva e gestão de "
                 "computadores)? Assim eu direciono sua solicitação corretamente.")
MENU_ASSUNTOS = ("Você precisa de: 1) suporte técnico ou abrir um chamado, 2) conhecer nossos serviços, planos e "
                 "orçamentos, ou 3) ajuda com pagamentos e contratos?")
# "quero mudar a resposta", "escolhi errado", "mudei de ideia": o cliente quer refazer a escolha do menu
RE_MUDAR_ESCOLHA = re.compile(r"\b(mudar|trocar|alterar|corrigir|refazer)\b.*\b(resposta|opcao|escolha|ideia)\b|"
                              r"\b(escolhi errado|digitei errado|respondi errado|me enganei|mudei de ideia|"
                              r"outra opcao|voltar (ao|para o|pro) menu)\b")
MARCAS_MENU = {"1) suporte tecnico": OPCOES_MENU, "suporte tecnico, comercial ou financeiro": OPCOES_MENU,
               "gostaria de contratar: 1) solucoes de tecnologia": OPCOES_SERVICO}


def escolha_de_menu(texto: str, historico: list[dict]) -> str | None:
    """Se o bot acabou de oferecer um menu, interpreta a resposta curta do cliente (número ou palavra).
    Pula respostas de 'não entendi' e mensagens vazias, para não perder o menu que estava aberto."""
    if not historico or not texto or not texto.strip():
        return None
    opcoes = None
    for h in reversed(historico[-3:]):
        resposta = normalizar(h["resposta"] or "")
        opcoes = next((o for marca, o in MARCAS_MENU.items() if marca in resposta), None)
        # pula também a resposta da opção escolhida ("...Quer que eu te passe para um consultor?"): assim o
        # cliente que escolheu "1" e depois digita "3" consegue trocar de opção
        if opcoes or not (resposta.startswith(("nao entendi", "sua mensagem chegou vazia"))
                          or h["mensagem"] in ("(vazia)", "")
                          or normalizar(OFERTA_CONSULTOR) in resposta):
            break
    if not opcoes:
        return None
    n = re.sub(r"[^\w ]", " ", normalizar(texto)).strip()
    n = re.sub(r"\s+", " ", n)
    n = re.sub(r"^(a |o |e |eh |quero |queria |seria |prefiro |pode ser |gostaria de )+", "", n)
    n = re.sub(r"( mesmo| por favor| pf| obrigad[oa])+$", "", n)
    for opcao, padrao in opcoes:
        if re.fullmatch(padrao, n):
            return opcao
    return None


# Contratação: "pra contratar o serviço", "quero um orçamento" (não confundir com "contrato", que é outra regra)
RE_CONTRATAR = re.compile(r"\b(contrat(ar|acao|ando|amos|aria)|orcamentos?|propostas?|cotacao)\b")
OFERTA_CONSULTOR = "Quer que eu te passe para um consultor para montar a proposta?"
RE_SIM = re.compile(r"(sim|s|ss|quero|pode|pode ser|pode sim|claro|bora|vamos|isso|por favor|com certeza|"
                    r"sim,? (por favor|quero|pode|claro)|quero sim)")


# Nome do cliente: se ele não preencheu o campo, o assistente pergunta ao transferir para um atendente,
# para o chamado não chegar como "Cliente: não informado".
PERGUNTA_NOME = "Ah, e para o atendente saber com quem vai falar: qual é o seu nome?"
PERGUNTA_NOME_MARCA = "qual e o seu nome"
RE_PREFIXO_NOME = re.compile(r"^(o meu nome e|meu nome e|meu nome eh|me chamo|pode me chamar de|eu sou o|eu sou a|"
                             r"eu sou|sou o|sou a|sou|aqui e o|aqui e a|aqui e|e o|e a)\s+")
NAO_E_NOME = {"nao", "sim", "ok", "oi", "ola", "obrigado", "obrigada", "valeu", "blz", "beleza", "tudo", "bem",
              "atendente", "humano", "pessoa", "ninguem", "cliente", "empresa", "suporte", "ajuda", "urgente",
              "prefiro", "depois", "agora", "isso", "certo", "claro", "pode", "quero", "preciso", "porque",
              "sistema", "internet", "computador", "problema", "erro", "senha", "boleto", "fatura", "contrato",
              "muito", "ruim", "pessimo", "pessima", "demora", "ainda", "nada", "cansado", "cansada", "logo",
              "hoje", "ontem", "amanha", "bom", "boa", "otimo", "otima", "entendi", "perfeito", "combinado", "show",
              "rapido", "lento", "parado", "caiu", "funciona", "aguardo", "aguardando", "esperando", "espera"}
# palavras com cara de verbo ("demorou", "esperando", "cansei"): uma resposta em minúsculas assim não é nome
RE_VERBO = re.compile(r"(ou|ei|ando|endo|indo|ado|ada|ido|ida|aram|eram|iram|ar|er|ir)$")
CONECTIVOS_NOME = {"da", "de", "do", "das", "dos", "e"}


def nome_informado(texto: str) -> str | None:
    """'Guilherme', 'Meu nome é Ana Souza', 'Sou o Gui' → nome formatado; outra coisa → None."""
    original = re.sub(r"\s+", " ", (texto or "").strip().strip(".!,;:😊🙂👍"))
    n = normalizar(original)  # mesmo tamanho do original (acentos só somem), dá para cortar o prefixo pelo índice
    m = RE_PREFIXO_NOME.match(n)
    resto = original[m.end():] if m else original
    if not re.fullmatch(r"[A-Za-zÀ-ÿ']{2,}(?: [A-Za-zÀ-ÿ']+){0,3}", resto):
        return None
    palavras = normalizar(resto).split()
    if any(p in NAO_E_NOME or (p in PALAVRAS_GENERICAS and p not in CONECTIVOS_NOME) for p in palavras):
        return None
    if _tem(normalizar(resto), TERMOS_IRRITACAO):
        return None
    if not m:  # sem "meu nome é"/"sou": precisa parecer nome
        capitalizado = all(p[:1].isupper() for p in resto.split() if p.lower() not in CONECTIVOS_NOME)
        if not capitalizado and (len(palavras) > 2 or any(RE_VERBO.search(p) for p in palavras)):
            return None
    return " ".join(p.lower() if p.lower() in CONECTIVOS_NOME and i else p[:1].upper() + p[1:].lower()
                    for i, p in enumerate(resto.split()))


def falou_em_contratar(n: str, historico: list[dict]) -> bool:
    """O cliente falou em contratar nesta mensagem ou nas últimas da conversa?"""
    return bool(RE_CONTRATAR.search(n)) or any(RE_CONTRATAR.search(normalizar(h["mensagem"] or ""))
                                               for h in historico[-3:])


MSG_TRANSFERENCIA_DIRETA = ("Certo{nome}! Vou te transferir agora para um dos nossos atendentes "
                            "(protocolo {t}).")
MSG_TRANSFERENCIA = ("Perfeito{nome}, já anotei o assunto. Vou te transferir agora para um dos nossos atendentes "
                     "(protocolo {t}), que já vai chegar sabendo do seu caso.")
MSG_TRIAGEM = ("Claro{nome}, posso te passar para um atendente! Antes, me adianta o assunto? Muitas vezes eu "
               "consigo resolver na hora e, se não der, o atendente já chega sabendo de tudo.")
TERMOS_INSISTENCIA = ["agora", "ja falei", "ja disse", "so quero", "atendente", "humano", "pessoa", "nao quero robo",
                      "nao resolveu", "nao ajudou", "prefiro falar", "nao quero falar com voce"]
MSG_JA_EM_ATENDIMENTO_CURTA = ("Anotado{nome}, acrescentei ao seu atendimento (protocolo {t}). Um atendente vai "
                               "falar com você por aqui.")
MSG_REFORCO = ("Sinto muito pela dificuldade{nome}, entendo sua frustração. Registrei isso no seu atendimento "
               "(protocolo {t}) e reforcei a prioridade com a equipe: um atendente vai falar com você por aqui.")
# "não", "obrigado", "só isso" respondendo a "Posso te ajudar em algo mais?" → encerra com educação
RE_ENCERRAMENTO = re.compile(r"(nao|n|nao obrigad[oa]|nao precisa|so isso|era so isso|e so isso|obrigad[oa]|"
                             r"muito obrigad[oa]|valeu|ok|okay|blz|beleza|tudo certo|nada|nada mais|por enquanto nao|"
                             r"nao,? (era )?so isso)([ ,]+(obrigad[oa]|valeu))?")
PERGUNTAS_DE_FECHO = ("consigo te ajudar em algo mais", "consultor para montar a proposta", "posso te ajudar com mais alguma coisa", "ficou alguma duvida",
                      "em que mais posso ajudar")
MSG_JA_EM_ATENDIMENTO = ("Pode deixar{nome}: já estou te transferindo para um dos nossos atendentes (protocolo {t}) e "
                         "acrescentei esta mensagem ao seu atendimento. Consigo te ajudar em algo mais?")
MSG_AMBIGUA = ("Olá{nome}! Quero te ajudar, mas preciso de um pouco mais de detalhe. 😊 Você precisa de: "
               "1) suporte técnico ou abrir um chamado, 2) conhecer nossos serviços, planos e orçamentos, ou "
               "3) ajuda com pagamentos e contratos? Pode descrever o que aconteceu.")
MSG_FORA_ESCOPO = ("Esse assunto não faz parte dos serviços da Dino Tech, então precisa de um atendimento "
                   "especializado de outra área. Atuamos em três linhas: soluções de tecnologia, infraestrutura de "
                   "TI e suporte técnico. Posso te ajudar com algo nesse sentido?")
# ameaça de cancelar por insatisfação: o objetivo é reter o cliente, não "registrar o pedido"
MSG_RETENCAO = ("Entendi sua solicitação{nome}. Sinto muito pela experiência. Como cancelamento e reembolso "
                "precisam de análise da equipe responsável, já registrei seu pedido e vou te transferir para um "
                "responsável da nossa equipe (protocolo {t}). Enquanto isso, pode me contar o que aconteceu? Se for "
                "algo que eu consiga resolver por aqui, já te ajudo.")

# motivo → setor de destino, tipo (chamado ou oportunidade comercial), prioridade, rótulo e mensagem ao cliente.
# setor/prioridade None = definidos pela categoria/urgência da mensagem.
DESTINOS = {
    "risco_juridico": ("atendimento", "chamado", "critica", "Menção a Procon/jurídico", None),
    "financeiro": ("financeiro", "chamado", "alta", "Reclamação financeira",
                   "Sinto muito pelo transtorno{nome}. Vou te transferir para o nosso time financeiro, que vai "
                   "analisar a cobrança (protocolo {t}). Se tiver o número da fatura, pode me mandar aqui que eu "
                   "anexo ao atendimento."),
    "cancelamento_reembolso": ("comercial", "chamado", "alta", "Cancelamento/reembolso",
                               "Entendi sua solicitação{nome}. Como cancelamento e reembolso precisam de análise da "
                               "equipe responsável, já registrei seu pedido e vou te transferir para um dos nossos "
                               "atendentes (protocolo {t}). Enquanto isso, me conta: aconteceu algum problema? Se for "
                               "algo que eu consiga resolver por aqui, já te ajudo."),
    "urgencia_tecnica": ("suporte", "chamado", "critica", "Problema técnico urgente afetando a empresa",
                         "Entendi{nome}, isso é prioridade. Vou te transferir agora para o nosso time técnico, com "
                         "prioridade máxima (protocolo {t}). Me conta: o que exatamente parou e desde quando?"),
    "problema_tecnico": ("suporte", "chamado", "media", "Problema técnico sem solução no FAQ",
                         "Entendi{nome}, obrigado por explicar. Vou te transferir para um técnico do nosso time de "
                         "suporte, que vai te ajudar com isso (protocolo {t})."),
    "pedido_tecnico": ("suporte", "chamado", "alta", "Cliente pediu um técnico",
                       "Claro{nome}! Vou te transferir para um técnico do nosso time de suporte (protocolo {t}). "
                       "Me conta qual é o problema, para ele já chegar sabendo?"),
    "compromisso": ("comercial", "chamado", "media", "Pediu valor/prazo exato (depende de proposta)",
                    "Boa pergunta{nome}! Esse valor ou prazo exato depende do seu cenário, então não consigo "
                    "confirmar por aqui e prefiro não te passar nada impreciso. Vou te transferir para um dos nossos "
                    "consultores (protocolo {t})."),
    "contrato": ("comercial", "chamado", "alta", "Questão contratual",
                 "Entendi{nome}. Alterações e dúvidas sobre cláusulas de contrato são tratadas pela nossa equipe "
                 "comercial, então vou te transferir para um dos nossos atendentes (protocolo {t})."),
    # cliente insatisfeito = risco de perder o cliente → prioridade crítica (topo da fila)
    "cliente_insatisfeito": ("atendimento", "chamado", "alta", "Alta insatisfação do cliente",
                             "Entendo sua insatisfação{nome}. Sinto muito pela experiência. Como sua situação exige "
                             "atenção especial, vou encaminhar seu caso para a nossa equipe responsável, que vai "
                             "analisar o ocorrido (protocolo {t}). Enquanto isso, pode me contar o que aconteceu?"),
    "escalonamento": ("atendimento", "chamado", "alta", "Cliente pediu um responsável",
                      "Claro{nome}, entendo. Vou te transferir agora para um responsável da nossa equipe, com "
                      "prioridade (protocolo {t}). Pode me contar o que aconteceu, para ele já chegar sabendo do "
                      "seu caso?"),
    "pedido_humano": ("atendimento", "chamado", "alta", "Cliente pediu atendente humano",
                      "Claro{nome}! Vou te transferir para um dos nossos atendentes (protocolo {t}). Me conta o "
                      "assunto, para ele já chegar sabendo?"),
    "negociacao": ("comercial", "oportunidade", "alta", "Negociação de valores/condições",
                   "Entendi{nome}! Condições especiais e descontos são definidos pelo nosso time de vendas, então "
                   "vou te transferir para um dos nossos consultores (protocolo {t})."),
    "orcamento": ("comercial", "oportunidade", "media", "Pedido de orçamento/contratação",
                  "Que ótimo{nome}! Vou te transferir para um dos nossos consultores, que vai entender sua "
                  "necessidade e preparar a proposta (protocolo {t})."),
    "agendamento": ("comercial", "oportunidade", "media", "Pedido para falar com vendedor",
                    "Combinado{nome}! Vou te transferir para um dos nossos consultores comerciais (protocolo {t})."),
    "sem_cobertura_kb": (None, "chamado", "media", "Assunto não coberto pelo FAQ",
                         "Boa pergunta{nome}! Não tenho essa informação confirmada aqui e prefiro não te passar nada "
                         "impreciso. Vou te transferir para um dos nossos atendentes, que vai te responder "
                         "(protocolo {t})."),
    "baixa_confianca": (None, "chamado", "media", "Baixa confiança na resposta da IA",
                        "Boa pergunta{nome}! Não tenho essa informação confirmada aqui e prefiro não te passar nada "
                        "impreciso. Vou te transferir para um dos nossos atendentes, que vai te responder "
                        "(protocolo {t})."),
}
SETOR_POR_CATEGORIA = {"duvida_comercial": "comercial", "suporte_tecnico": "suporte"}
# Prioridade definida pela política da empresa: a urgência sugerida pela IA não sobe esses casos.
# (Crítica fica reservada a risco jurídico e a problema técnico que para a empresa.)
PRIORIDADE_FIXA = {"cliente_insatisfeito", "escalonamento", "cancelamento_reembolso", "financeiro", "contrato",
                   "pedido_humano", "pedido_tecnico", "negociacao", "orcamento", "agendamento", "compromisso"}
ORDEM_URGENCIA = {u: i for i, u in enumerate(URGENCIAS)}

# ------------------------------------------------------- mensagens conversacionais (IA + fatos fixos)
# A IA escreve o acolhimento e UMA pergunta para entender o problema; os FATOS (protocolo, setor, prazo)
# são sempre acrescentados por regra. Se a IA falhar ou escrever algo proibido, usamos o texto pronto.
FATOS = {
    "financeiro": "Vou te transferir para o nosso time financeiro, que vai analisar a cobrança (protocolo {t}).",
    "cancelamento_reembolso": "Como cancelamento e reembolso precisam de análise da equipe responsável, já registrei "
                              "seu pedido e vou te transferir para um dos nossos atendentes "
                              "(protocolo {t}).",
    "urgencia_tecnica": "Vou te transferir agora para o nosso time técnico, com prioridade máxima (protocolo {t}).",
    "pedido_tecnico": "Vou te transferir para um técnico do nosso time de suporte (protocolo {t}).",
    "problema_tecnico": "Vou te transferir para um técnico do nosso time de suporte, que vai te ajudar com isso "
                        "(protocolo {t}).",
    "compromisso": "Como isso depende do seu cenário, vou te transferir para um dos nossos consultores (protocolo {t}).",
    "contrato": "Vou te transferir para a nossa equipe comercial, que cuida dos contratos (protocolo {t}).",
    "cliente_insatisfeito": "Como sua situação exige atenção especial, vou encaminhar seu caso para a nossa equipe "
                            "responsável, que vai analisar o ocorrido (protocolo {t}).",
    "escalonamento": "Vou te transferir agora para um responsável da nossa equipe, com prioridade (protocolo {t}).",
    "pedido_humano": "Vou te transferir para um dos nossos atendentes (protocolo {t}).",
    "negociacao": "Vou te transferir para um dos nossos consultores (protocolo {t}).",
    "orcamento": "Vou te transferir para um dos nossos consultores, que vai preparar a proposta (protocolo {t}).",
    "agendamento": "Vou te transferir para um dos nossos consultores comerciais (protocolo {t}).",
    "sem_cobertura_kb": "Não tenho essa informação confirmada aqui, então vou te transferir para um dos nossos "
                        "atendentes, que vai te responder (protocolo {t}).",
    "baixa_confianca": "Não tenho essa informação confirmada aqui, então vou te transferir para um dos nossos "
                       "atendentes, que vai te responder (protocolo {t}).",
    "continuacao": "Já acrescentei isso ao seu atendimento (protocolo {t}) e estou te transferindo para a nossa equipe.",
    "retencao": "Como cancelamento e reembolso precisam de análise da equipe responsável, já registrei seu pedido e "
                "vou te transferir para um responsável da nossa equipe (protocolo {t}).",
}
SITUACOES = {
    "cliente_insatisfeito": "O cliente está insatisfeito. Um responsável humano já foi acionado com prioridade. "
                            "Acolha a frustração dele sem se justificar e pergunte o que aconteceu.",
    "escalonamento": "O cliente pediu para falar com um responsável/supervisor, que já foi acionado. "
                     "Acolha e pergunte o que aconteceu, para o responsável já chegar sabendo.",
    "pedido_humano": "O cliente pediu um atendente humano, que já foi acionado. Pergunte o assunto para adiantar.",
    "financeiro": "O cliente relata um problema de cobrança; o financeiro já foi acionado. Acolha e peça a "
                  "informação que ajuda a análise (qual fatura ou cobrança, sem pedir dados de cartão).",
    "cancelamento_reembolso": "O cliente quer cancelar ou pedir reembolso; o pedido já foi registrado para a equipe. "
                              "Mostre que se importa (\"que pena saber disso\") e, na pergunta, pergunte o que "
                              "aconteceu / se houve algum problema, dizendo que talvez dê para resolver agora. "
                              "Não tente convencer nem prometer nada.",
    "contrato": "O cliente tem uma questão sobre contrato; a equipe comercial foi acionada. Pergunte o que ele precisa.",
    "negociacao": "O cliente quer negociar condições; um consultor foi acionado. Pergunte o tamanho da empresa ou "
                  "quantos usuários, para o consultor preparar a proposta.",
    "orcamento": "O cliente quer contratar/receber proposta; um consultor foi acionado. Pergunte qual é a necessidade "
                 "principal (suporte, infraestrutura ou sistema) e o porte da empresa.",
    "agendamento": "O cliente quer falar com um vendedor; um consultor foi acionado. Pergunte o melhor período do dia "
                   "para o contato.",
    "sem_cobertura_kb": "Não temos essa informação confirmada (o sistema já avisa isso ao cliente logo depois do seu "
                        "texto). NÃO tente responder nem dar palpite. Agradeça a pergunta em uma frase curta e "
                        "pergunte um detalhe que ajude o especialista a responder melhor.",
    "baixa_confianca": "Não temos certeza da resposta (o sistema já avisa isso ao cliente). NÃO tente responder. "
                       "Agradeça a pergunta e pergunte um detalhe que ajude o especialista.",
    "urgencia_tecnica": "O cliente tem um problema técnico urgente que afeta a empresa; um técnico foi acionado com "
                        "prioridade máxima. Acolha com senso de urgência e pergunte o principal sintoma "
                        "(o que parou e desde quando).",
    "problema_tecnico": "O cliente descreveu um problema técnico (aparelho e sintoma); um técnico foi acionado. "
                        "Mostre que entendeu o problema com as palavras dele. NÃO pergunte o que já foi dito; se "
                        "faltar algo útil (desde quando, se afeta mais pessoas), pergunte só isso.",
    "pedido_tecnico": "O cliente pediu para falar com um técnico, que já foi acionado. Pergunte qual é o problema "
                      "técnico, para o técnico chegar sabendo.",
    "compromisso": "O cliente pediu um valor ou prazo exato/garantido, que não podemos confirmar aqui porque depende "
                   "do cenário dele (o sistema já explica isso). Seja transparente e pergunte um dado que ajude o "
                   "consultor (porte da empresa, quantidade de usuários ou escopo).",
    "retencao": "O cliente está insatisfeito e ameaça cancelar; um responsável foi acionado com prioridade máxima. "
                "Acolha a frustração sem tentar convencer nem prometer nada e pergunte o que está acontecendo.",
    "continuacao": "O cliente já tem um protocolo aberto e acabou de mandar mais informações. Mostre que entendeu "
                   "o que ele contou (com as palavras dele). NÃO pergunte de novo o que aconteceu: se ainda faltar "
                   "um detalhe útil (quando, onde, quem foi afetado), pergunte só ele; se não faltar, deixe a "
                   "pergunta vazia.",
    "ambigua": "A mensagem está vaga e ainda não há chamado aberto. Somos uma empresa de TI: tente entender o problema "
               "com uma pergunta específica baseada no que o cliente escreveu (ex.: o que não funciona, desde quando, "
               "se afeta mais pessoas).",
    "fora_escopo": "O cliente perguntou algo que a Dino Tech NÃO faz. Diga isso com gentileza em uma frase e, se "
                   "houver relação, cite no máximo UM serviço nosso parecido, em poucas palavras, escolhido SOMENTE "
                   "desta lista: {servicos}. Não liste todos os serviços. Na pergunta, ofereça ajuda com tecnologia.",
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
- NÃO pergunte algo que o cliente já explicou na conversa anterior; se ele já deu o assunto/detalhes, deixe a
  pergunta vazia.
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
        # lista curta e sem números (a IA copiaria "1) 2) 3)" e a validação rejeitaria)
        servicos = ("sistemas web sob medida, automação de processos, integrações, consultoria, redes, servidores, "
                    "nuvem, cópias de segurança, proteção, atendimento técnico remoto e presencial, manutenção "
                    "preventiva, gestão de computadores")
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
        # uma palavra forte ("insatisfeito", "absurdo") basta; sinais fracos (CAIXA ALTA, "!!!") precisam ser 2
        ("cliente_insatisfeito", _tem(n, TERMOS_IRRITACAO) or (irrit if len(irrit) >= 2 else []),
         cls["sentimento"] == "muito_negativo" or cls["categoria"] == "reclamacao"),
        # Atendente, orçamento e vendedor só por pedido explícito (termos): nos testes, a IA sugeria
        # "atendente" para perguntas que o FAQ responde (ex.: "minha internet está lenta").
        ("escalonamento", _tem(n, TERMOS_ESCALONAMENTO), False),
        ("urgencia_tecnica", _tem(n, TERMOS_URGENCIA), False),
        ("compromisso", _tem(n, TERMOS_COMPROMISSO), False),
        ("pedido_tecnico", _tem(n, TERMOS_TECNICO), False),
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

def sem_protocolo_repetido(resposta: str | None, protocolo: str, historico: list[dict]) -> str | None:
    """Se o bot já informou o protocolo antes nesta conversa, tira o "(protocolo 123456)" da nova mensagem."""
    if not resposta or not any(protocolo in (h.get("resposta") or "") for h in historico):
        return resposta
    texto = re.sub(rf"\s*\(protocolo {protocolo}\)", "", resposta)
    texto = re.sub(rf"\s*Seu protocolo de atendimento é {protocolo}\.", "", texto)
    texto = re.sub(r"\s+([,.;:])", r"\1", texto)  # "atendimento ." → "atendimento."
    return texto.strip()


def _com_protocolo(resposta: str, protocolo: str) -> str:
    """Garante que a mensagem informa o protocolo (usado na primeira resposta da conversa)."""
    return resposta if protocolo in resposta else f"{resposta}\n\nSeu protocolo de atendimento é {protocolo}."


def processar_mensagem(texto: str, nome: str | None = None, telefone: str | None = None, canal: str = "whatsapp",
                       protocolo: str | None = None) -> dict:
    t0 = time.perf_counter()
    etapas: list[dict] = []

    def etapa(nome_etapa, detalhe, tipo):
        etapas.append({"etapa": nome_etapa, "detalhe": detalhe, "tipo": tipo})

    # 0. protocolo da conversa (6 dígitos): o chat do site já recebe ao abrir; pelo webhook, reaproveita o
    #    protocolo recente do mesmo telefone ou abre um novo, informado logo na primeira resposta
    novo_protocolo = False
    if protocolo and re.fullmatch(r"\d{6}", protocolo) and not db.conversa_existe(protocolo):
        # o chat já mostrou este número ao cliente (ex.: servidor reiniciado com a página aberta): mantém o mesmo
        db.nova_conversa(nome, telefone, canal, protocolo)
    elif not db.conversa_existe(protocolo):
        protocolo = db.protocolo_recente(telefone)
        if not protocolo:
            protocolo, novo_protocolo = db.nova_conversa(nome, telefone, canal), True
            etapa("Protocolo", f"Nova conversa: protocolo {protocolo}", "regra")

    # 1. validação + proteção de dados pessoais
    texto, removidos = proteger_dados((texto or "").strip())
    mensagem_cliente = texto  # o que o cliente escreveu (o menu pode trocar o texto pela pergunta do FAQ)
    if removidos:
        etapa("Proteção de dados", f"{' e '.join(removidos)} mascarado(s) antes da IA e do banco", "regra")
    # Atendente humano na conversa: o bot fica em silêncio e a mensagem vai direto para o atendente.
    ativo = db.atendente_ativo(protocolo)
    if ativo:
        db.adicionar_mensagem(protocolo, "cliente", texto or "(vazia)", nome)
        etapa("Atendimento humano", f"{ativo['responsavel']} está na conversa → mensagem entregue a ele(a); "
                                    "o assistente não responde", "regra")
        return {"status": "com_atendente", "resposta": None, "atendente": ativo["responsavel"],
                "protocolo": protocolo, "ticket_id": ativo["id"], "atendimento_id": None,
                "categoria": "-", "urgencia": ativo["prioridade"], "sentimento": "-", "fontes": [],
                "setor": ativo["setor"], "tipo": ativo["tipo"], "motivo_transbordo": None, "motor": "humano",
                "tempo_ms": int((time.perf_counter() - t0) * 1000), "etapas": etapas}

    historico = db.historico_conversa(protocolo)  # memória: últimas trocas desta conversa
    # Nome do cliente: o do campo do chat ou o que ele respondeu ao assistente nesta conversa.
    nome = (nome or "").strip() or None
    guardado = db.nome_da_conversa(protocolo)
    if nome and nome != guardado:
        db.definir_nome(protocolo, nome)
    nome = nome or guardado
    vocativo = f", {nome.split()[0]}" if nome else ""

    # O assistente pediu o nome ao transferir ("qual é o seu nome?") e o cliente respondeu com ele.
    ultima = normalizar(historico[-1]["resposta"] or "") if historico else ""
    informado = nome_informado(texto) if not nome and PERGUNTA_NOME_MARCA in ultima else None
    if informado:
        db.definir_nome(protocolo, informado)
        aberto = db.chamado_aberto_da_conversa(protocolo)
        etapa("Nome do cliente", f"Cliente informou o nome: {informado} → gravado na conversa e no chamado", "regra")
        resultado = {"categoria": "ambigua", "urgencia": aberto["prioridade"] if aberto else "baixa",
                     "sentimento": "neutro", "fontes": [], "motivo_transbordo": None,
                     "setor": aberto["setor"] if aberto else None, "tipo": aberto["tipo"] if aberto else None,
                     "status": ("encaminhado_comercial" if aberto and aberto["tipo"] == "oportunidade"
                                else "transbordo_humano" if aberto else "aguardando_cliente"),
                     "resposta": (f"Prazer, {informado.split()[0]}! Já anotei seu nome no atendimento. "
                                  + ("Um atendente vai falar com você por aqui." if aberto
                                     else "Em que posso te ajudar?")),
                     "tempo_ms": int((time.perf_counter() - t0) * 1000), "motor": "regras",
                     "nome_cliente": informado}
        atendimento_id = db.salvar_atendimento({**resultado, "canal": canal, "cliente_nome": informado,
                                                "cliente_telefone": telefone, "mensagem": mensagem_cliente,
                                                "protocolo": protocolo})
        etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")
        return {**resultado, "atendimento_id": atendimento_id, "ticket_id": aberto["id"] if aberto else None,
                "protocolo": protocolo, "etapas": etapas}

    # Resposta a um menu que o próprio bot ofereceu ("1) suporte técnico, 2) serviços…" ou
    # "suporte técnico, comercial ou financeiro?"): o cliente pode responder com o número ou a palavra.
    opcao = escolha_de_menu(texto, historico)
    contratacao = bool(opcao and opcao.endswith("?"))  # escolheu um serviço no menu "qual serviço quer contratar?"
    if opcao == "servicos":
        etapa("Menu", f"Cliente escolheu '{texto}' → serviços, planos e orçamentos", "regra")
        texto = "Quais serviços vocês oferecem?"  # segue o fluxo normal (resposta do FAQ)
    elif opcao and opcao.endswith("?"):  # escolha no menu de serviços → pergunta equivalente ao FAQ
        etapa("Menu", f"Cliente escolheu '{texto}' → \"{opcao}\"", "regra")
        texto = opcao
    elif opcao:
        etapa("Menu", f"Cliente escolheu '{texto}' → {opcao}", "regra")
        resultado = {"categoria": "ambigua", "urgencia": "baixa", "sentimento": "neutro", "fontes": [],
                     "motivo_transbordo": None, "setor": None, "tipo": None, "status": "aguardando_cliente",
                     "resposta": RESPOSTA_MENU[opcao].format(nome=vocativo),
                     "tempo_ms": int((time.perf_counter() - t0) * 1000), "motor": "regras"}
        atendimento_id = db.salvar_atendimento({**resultado, "canal": canal, "cliente_nome": nome,
                                                "cliente_telefone": telefone, "mensagem": mensagem_cliente,
                                                "protocolo": protocolo})
        etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")
        return {**resultado, "atendimento_id": atendimento_id, "ticket_id": None, "protocolo": protocolo,
                "etapas": etapas}

    # "não" / "obrigado" / "só isso" logo depois de "Posso te ajudar em algo mais?" → encerra com educação
    # (com um chamado já aberto, "não", "ok", "obrigado" também encerram, em vez de repetir a transferência)
    ultima_bot = normalizar(historico[-1]["resposta"] or "") if historico else ""
    aceitou_consultor = bool(texto and normalizar(OFERTA_CONSULTOR) in ultima_bot
                             and RE_SIM.fullmatch(normalizar(texto).strip(" !.,?😊🙂👍")))
    aberto_fecho = db.chamado_aberto_da_conversa(protocolo) if historico else None
    # "quero mudar a resposta" / "escolhi errado": mostra de novo o último menu oferecido, para o cliente refazer
    # a escolha (em vez de "não entendi")
    if texto and historico and not aberto_fecho and RE_MUDAR_ESCOLHA.search(normalizar(texto)):
        ultimo_menu = next((o for h in reversed(historico) for marca, o in MARCAS_MENU.items()
                            if marca in normalizar(h["resposta"] or "")), None)
        menu = (MENU_SERVICOS if ultimo_menu is OPCOES_SERVICO else MENU_ASSUNTOS if ultimo_menu
                else "Me conta: o que você gostaria de mudar, ou em que posso te ajudar agora?")
        etapa("Mudança de escolha", "Cliente quer refazer a escolha → mostra o menu de novo (sem IA)", "regra")
        resultado = {"categoria": "ambigua", "urgencia": "baixa", "sentimento": "neutro", "fontes": [],
                     "motivo_transbordo": None, "setor": None, "tipo": None, "status": "aguardando_cliente",
                     "resposta": f"Sem problema{vocativo}! {menu}",
                     "tempo_ms": int((time.perf_counter() - t0) * 1000), "motor": "regras"}
        atendimento_id = db.salvar_atendimento({**resultado, "canal": canal, "cliente_nome": nome,
                                                "cliente_telefone": telefone, "mensagem": mensagem_cliente,
                                                "protocolo": protocolo})
        etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")
        return {**resultado, "atendimento_id": atendimento_id, "ticket_id": None, "protocolo": protocolo,
                "etapas": etapas}
    # "sim" respondendo a "Posso te ajudar com mais alguma coisa?" → pergunta em que, em vez de "não entendi"
    if (texto and not aceitou_consultor and not aberto_fecho
            and RE_SIM.fullmatch(normalizar(texto).strip(" !.,?😊🙂👍"))
            and any(p in ultima_bot for p in PERGUNTAS_DE_FECHO)):
        etapa("Continuação", "Cliente disse que precisa de mais ajuda → pergunta o assunto (sem IA)", "regra")
        resultado = {"categoria": "ambigua", "urgencia": "baixa", "sentimento": "neutro", "fontes": [],
                     "motivo_transbordo": None, "setor": None, "tipo": None, "status": "aguardando_cliente",
                     "resposta": f"Claro{vocativo}! Me conta: em que mais posso te ajudar?",
                     "tempo_ms": int((time.perf_counter() - t0) * 1000), "motor": "regras"}
        atendimento_id = db.salvar_atendimento({**resultado, "canal": canal, "cliente_nome": nome,
                                                "cliente_telefone": telefone, "mensagem": mensagem_cliente,
                                                "protocolo": protocolo})
        etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")
        return {**resultado, "atendimento_id": atendimento_id, "ticket_id": None, "protocolo": protocolo,
                "etapas": etapas}
    if (texto and not aceitou_consultor and RE_ENCERRAMENTO.fullmatch(normalizar(texto).strip(" !.,?😊🙂👍"))
            and (aberto_fecho or any(p in ultima_bot for p in PERGUNTAS_DE_FECHO))):
        resposta = (f"Combinado{vocativo}! Seu atendimento já está com a nossa equipe e um "
                    "atendente vai falar com você por aqui. Obrigado pela paciência!" if aberto_fecho else
                    f"Combinado{vocativo}! Se precisar de algo mais, é só chamar por aqui. Obrigado pelo contato! 😊")
        etapa("Encerramento", "Cliente disse que não precisa de mais nada → despedida (sem IA)", "regra")
        resultado = {"categoria": "ambigua", "urgencia": "baixa", "sentimento": "neutro", "fontes": [],
                     "motivo_transbordo": None, "setor": None, "tipo": None,
                     "status": "transbordo_humano" if aberto_fecho else "respondido_ia", "resposta": resposta,
                     "tempo_ms": int((time.perf_counter() - t0) * 1000), "motor": "regras"}
        atendimento_id = db.salvar_atendimento({**resultado, "canal": canal, "cliente_nome": nome,
                                                "cliente_telefone": telefone, "mensagem": mensagem_cliente,
                                                "protocolo": protocolo})
        etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")
        return {**resultado, "atendimento_id": atendimento_id, "ticket_id": None, "protocolo": protocolo,
                "etapas": etapas}

    if texto and eh_elogio(normalizar(texto)):
        etapa("Elogio", "Cliente elogiou → agradece e registra o feedback (sem IA, sem chamado)", "regra")
        resultado = {"categoria": "elogio", "urgencia": "baixa", "sentimento": "positivo", "fontes": [],
                     "motivo_transbordo": None, "setor": None, "tipo": None, "status": "respondido_ia",
                     "resposta": MSG_ELOGIO.format(nome=vocativo),
                     "tempo_ms": int((time.perf_counter() - t0) * 1000), "motor": "regras"}
        if novo_protocolo:
            resultado["resposta"] = _com_protocolo(resultado["resposta"], protocolo)
        atendimento_id = db.salvar_atendimento({**resultado, "canal": canal, "cliente_nome": nome,
                                                "cliente_telefone": telefone, "mensagem": mensagem_cliente,
                                                "protocolo": protocolo})
        etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")
        return {**resultado, "atendimento_id": atendimento_id, "ticket_id": None, "protocolo": protocolo,
                "etapas": etapas}

    if RE_SAUDACAO.fullmatch(normalizar(texto).strip(" !.,?😊🙂👋")):
        # saudação pura: boas-vindas imediatas, sem gastar chamada de IA
        etapa("Saudação", "Mensagem só de cumprimento → boas-vindas (sem IA)", "regra")
        resposta = (f"Olá{vocativo}! 👋 Sou o assistente virtual da Dino Tech. Posso tirar dúvidas sobre nossos "
                    "serviços, planos, prazos e pagamentos, ajudar com suporte técnico ou chamar um atendente. "
                    "Como posso te ajudar?") if not historico else f"Oi{vocativo}! Em que mais posso ajudar?"
        resultado = {"categoria": "ambigua", "urgencia": "baixa", "sentimento": "neutro", "fontes": [],
                     "motivo_transbordo": None, "setor": None, "tipo": None, "status": "aguardando_cliente",
                     "resposta": _com_protocolo(resposta, protocolo) if novo_protocolo else resposta,
                     "tempo_ms": int((time.perf_counter() - t0) * 1000), "motor": "regras"}
        atendimento_id = db.salvar_atendimento({**resultado, "canal": canal, "cliente_nome": nome,
                                                "cliente_telefone": telefone, "mensagem": mensagem_cliente,
                                                "protocolo": protocolo})
        etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")
        return {**resultado, "atendimento_id": atendimento_id, "ticket_id": None, "protocolo": protocolo,
                "etapas": etapas}
    legivel = len(re.findall(r"[a-zA-ZÀ-ÿ]", texto)) >= 2
    if not legivel:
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
    protocolo_aberto = db.chamado_aberto_da_conversa(protocolo) if historico else None
    if not artigos and texto and historico:
        # pergunta de continuação ("e para 10 usuários?"): busca junto com a mensagem anterior do cliente
        artigos = buscar_base(f"{historico[-1]['mensagem']} {texto}")
    if historico:
        etapa("Memória", f"{len(historico)} mensagem(ns) anterior(es) deste cliente usadas como contexto", "regra")
    resultado = {"categoria": cls["categoria"], "urgencia": cls["urgencia"], "sentimento": cls["sentimento"],
                 "fontes": [], "motivo_transbordo": None, "setor": None, "tipo": None}

    # 3. regras de encaminhamento (determinísticas, prevalecem sobre a IA)
    motivo, porque = regra_de_encaminhamento(n, texto, cls) if texto else (None, "")
    produto = produto_a_venda(n) if texto else None
    item_fora = None
    if produto and motivo in (None, "orcamento", "agendamento", "pedido_humano", "negociacao", "compromisso"):
        # "vocês vendem celular?": não somos loja → explica o que fazemos (regra fixa, sem IA)
        motivo = None
        cls["categoria"] = resultado["categoria"] = "fora_escopo"
        etapa("Fora do escopo", f"Compra/venda de produto ({produto}) → a Dino Tech não vende equipamentos", "regra")
    elif (item_fora := item_fora_de_ti(n) if texto else None) and motivo in (
            None, "orcamento", "agendamento", "pedido_humano", "negociacao", "compromisso", "pedido_tecnico"):
        # "meu fogão não funciona": não é TI → explica o que fazemos, sem abrir chamado (regra fixa, sem IA)
        motivo = None
        cls["categoria"] = resultado["categoria"] = "fora_escopo"
        cls["urgencia"] = resultado["urgencia"] = "baixa"  # não é assunto da empresa: não entra como problema
        etapa("Fora do escopo", f"Aparelho que não é de TI ({item_fora}) → a Dino Tech não faz esse conserto", "regra")
    elif motivo is None and texto and problema_com_sintoma(n):
        # o cliente já disse o aparelho e o sintoma: é suporte técnico, não precisa perguntar de novo
        cls["categoria"] = resultado["categoria"] = "suporte_tecnico"
        if not assunto_proprio:  # sem solução no FAQ → técnico
            motivo, porque = "problema_tecnico", "aparelho com sintoma informado"
    elif motivo is None and _tem(n, TERMOS_FORA_ESCOPO):
        cls["categoria"] = resultado["categoria"] = "fora_escopo"  # regra fixa vale mesmo se a IA classificar outra coisa
    elif cls["categoria"] == "fora_escopo" and _tem(n, ["voces", "empresa", "dino tech", "dino", "seus", "suas"]):
        # pergunta sobre a própria Dino Tech que o FAQ não cobre ("quantos funcionários?"): não é fora do escopo,
        # é informação que não temos → admitir e encaminhar
        cls["categoria"] = resultado["categoria"] = "duvida_comercial"
    # Pediu atendente para contratar ("quero falar com um atendente pra contratar o serviço"): o assunto já está
    # dito → oportunidade comercial direto, sem a triagem "me adianta o assunto?"
    if motivo == "pedido_humano" and RE_CONTRATAR.search(n):
        motivo, porque = "orcamento", "pediu atendente para contratar"
    # Mensagem vaga ("Quero contratar.", "Quero falar com alguém."): pergunta antes de abrir chamado.
    # Só casos graves detectados por termos (cancelamento, cobrança, irritação...) seguem direto.
    if texto and not produto and mensagem_vaga(texto) and (motivo in (None, "orcamento", "agendamento", "pedido_humano")
                                                           or porque == "identificado pela IA"):
        if motivo:
            etapa("Mensagem vaga", f"{DESTINOS[motivo][3]} sem assunto definido → esclarecer antes", "regra")
        if motivo == "orcamento" and historico and falou_em_contratar("", historico):
            # "quero contratar" depois de já ter escolhido o serviço na conversa: não pergunta de novo
            porque = "contratação com o serviço já informado na conversa"
        else:
            motivo, cls["categoria"], resultado["categoria"] = None, "ambigua", "ambigua"
    if aceitou_consultor:
        motivo, porque = "orcamento", "cliente aceitou falar com um consultor"
        cls["categoria"] = resultado["categoria"] = "duvida_comercial"
    # Triagem: antes de chamar um atendente, o bot pergunta o assunto (uma vez por conversa) para tentar resolver.
    # Se o cliente insistir ou não trouxer um assunto novo, aí sim o atendente é chamado.
    triado = db.houve_triagem(protocolo)
    chamado_atual = db.chamado_aberto_da_conversa(protocolo)
    triagem = False
    if motivo == "pedido_humano" and not triado and not chamado_atual:
        motivo, triagem = None, True
        etapa("Triagem", "Pedido de atendente → antes, pergunta o assunto para tentar resolver", "regra")
    elif (triado and not chamado_atual and motivo is None and texto
          and legivel and (mensagem_vaga(texto) or _tem(n, TERMOS_INSISTENCIA))):
        motivo, porque = "pedido_humano", "cliente insistiu depois da triagem"
        if falou_em_contratar(n, historico):  # o assunto dado foi contratar → consultor comercial
            motivo, porque = "orcamento", "cliente quer contratar (assunto já informado)"
        etapa("Triagem", "Cliente insistiu ou não trouxe assunto novo → chama o atendente", "regra")
    if triagem:
        resultado.update(status="aguardando_cliente", motivo_transbordo="triagem_atendente",
                         resposta=MSG_TRIAGEM.format(nome=vocativo))
    elif motivo:
        etapa("Regra de encaminhamento", f"{DESTINOS[motivo][3]} ({porque})", "regra")
        if motivo == "cancelamento_reembolso":
            resultado["categoria"] = "cancelamento_reembolso"
        elif motivo in ("risco_juridico", "cliente_insatisfeito", "escalonamento", "financeiro"):
            resultado["categoria"] = "reclamacao"
        elif motivo in ("negociacao", "orcamento", "agendamento", "contrato") and resultado["categoria"] in ("ambigua", "fora_escopo"):
            resultado["categoria"] = "duvida_comercial"
    elif cls["categoria"] == "ambigua":
        resultado["status"] = "aguardando_cliente"
        if texto:  # registra a intenção provável ("Preciso de ajuda com meu computador" → suporte técnico)
            resultado["categoria"] = categoria_provavel(n)
        if not protocolo_aberto:  # com protocolo aberto, o bloco de continuidade responde
            pronto = esclarecimento(n, vocativo) if texto else None
            conv = None if pronto else (conversar("ambigua", texto, nome, historico) if texto else None)
            if pronto:
                etapa("Resposta", "Mensagem vaga → pergunta de esclarecimento (sem chamado)", "regra")
                resultado["resposta"] = pronto
            elif conv:
                etapa("Resposta", "Mensagem vaga → pergunta para entender o problema (sem chamado)", "ia")
                resultado["resposta"] = " ".join(filter(None, conv))
            else:
                etapa("Resposta", "Mensagem ambígua → pedido de esclarecimento (sem chamado)", "regra")
                if texto and not legivel:  # sem texto legível ("h", "??", "...")
                    resultado["resposta"] = (f"Não consegui entender sua mensagem{vocativo}. Pode escrever de novo, "
                                             "em poucas palavras?" + (" Se preferir, é só dizer \"atendente\" que "
                                             "eu te transfiro." if triado else ""))
                elif not texto and historico:  # mensagem vazia no meio da conversa (ex.: Enter sem querer)
                    resultado["resposta"] = (f"Sua mensagem chegou vazia{vocativo}. Pode escrever de novo, por "
                                             "favor? Se for sobre a pergunta anterior, é só responder a ela.")
                else:
                    resultado["resposta"] = (MSG_AMBIGUA.format(nome=vocativo) if not historico else
                                             f"Não entendi bem{vocativo}. Pode me explicar com um pouco mais de "
                                             "detalhe o que você precisa?")
    elif cls["categoria"] == "fora_escopo" and produto:
        etapa("Resposta", "Não vendemos equipamentos → explica os serviços da Dino Tech", "regra")
        resultado.update(status="fora_escopo",
                         resposta=MSG_NAO_VENDEMOS.format(nome=vocativo, produto=nome_do_produto(produto)))
    elif cls["categoria"] == "fora_escopo" and item_fora:
        etapa("Resposta", "Não consertamos esse aparelho → explica os serviços da Dino Tech", "regra")
        resultado.update(status="fora_escopo", resposta=MSG_NAO_ATENDEMOS.format(nome=vocativo, item=item_fora))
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
            if contratacao or (falou_em_contratar(n, []) and resultado["categoria"] == "duvida_comercial"):
                # o cliente quer contratar: além da informação, oferece o próximo passo
                base = resultado["resposta"].removesuffix(FECHO)
                if "consultor" not in normalizar(base):
                    resultado["resposta"] = f"{base} {OFERTA_CONSULTOR}"

    # 7. encaminhamento: não responde automaticamente → chamado ou oportunidade comercial
    chave_msg = motivo  # qual mensagem usar (pode virar "retencao")
    if motivo:
        setor, tipo, prioridade, rotulo, msg = DESTINOS[motivo]
        setor = setor or SETOR_POR_CATEGORIA.get(resultado["categoria"], "atendimento")
        if prioridade is None:
            prioridade = resultado["urgencia"]
        elif (motivo not in PRIORIDADE_FIXA and tipo == "chamado"
              and ORDEM_URGENCIA[resultado["urgencia"]] > ORDEM_URGENCIA[prioridade]):
            prioridade = resultado["urgencia"]  # nunca rebaixa uma urgência maior
        if triado and motivo in ("pedido_humano", "sem_cobertura_kb", "baixa_confianca"):
            # o bot já perguntou o assunto antes: agora só transfere, sem perguntar de novo
            # "já anotei o assunto" só quando o cliente disse um assunto; se só insistiu, transfere direto
            msg = MSG_TRANSFERENCIA_DIRETA if mensagem_vaga(texto) else MSG_TRANSFERENCIA
            chave_msg = None
            etapa("Triagem", "Assunto já informado → transfere sem repetir a pergunta", "regra")
        if motivo == "cancelamento_reembolso" and _tem(n, TERMOS_IRRITACAO):
            # ameaça de cancelar com insatisfação: mensagem de retenção (prioridade alta, como na política)
            msg, chave_msg = MSG_RETENCAO, "retencao"
            etapa("Retenção", "Cancelamento com insatisfação → mensagem de retenção", "regra")
        resultado.update(urgencia=prioridade, setor=setor, tipo=tipo, motivo_transbordo=motivo,
                         status="encaminhado_comercial" if tipo == "oportunidade" else "transbordo_humano")
        resumo = (f"Cliente: {nome or 'não informado'} ({telefone or 's/ telefone'})\n"
                  f"Pedido: {cls.get('resumo') or texto[:160]}\n"
                  f"Categoria: {resultado['categoria']} | Prioridade: {prioridade} | Sentimento: {resultado['sentimento']}\n"
                  f"Destino: {setor} ({'oportunidade comercial' if tipo == 'oportunidade' else 'chamado'})\n"
                  f"Motivo: {rotulo}\n"
                  f"Por que foi encaminhado: {porque or 'não coberto pelo FAQ / baixa confiança'}")
        if historico:  # o atendente vê a conversa toda, não só a última mensagem
            resumo += "\nConversa até aqui: " + " | ".join(h["mensagem"] for h in historico)
        if cls.get("dados_faltantes"):
            resumo += f"\nDados faltantes: {cls['dados_faltantes']}"
        resultado["_ticket"] = (prioridade, rotulo, resumo, artigos[0]["conteudo"] if artigos else None,
                                setor, tipo, msg or MSG_TRANSBORDO[prioridade])

    # continuidade: se o cliente já tem um protocolo aberto, a nova mensagem entra nele (sem abrir outro)
    ticket_id = None
    aberto = None
    if motivo or resultado.get("status") == "aguardando_cliente":
        aberto = db.chamado_aberto_da_conversa(protocolo)
        mesmo_assunto = (not motivo or motivo in ("pedido_humano", "cliente_insatisfeito", "escalonamento",
                                                  "sem_cobertura_kb", "baixa_confianca")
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
                resposta = " ".join(filter(None, [conv[0], FATOS["continuacao"].format(t=protocolo, prazo=prazo),
                                                  conv[1]]))
            elif motivo in ("cliente_insatisfeito", "escalonamento"):
                # reclamou de novo: acolhe a frustração e reforça a prioridade (não repete a mensagem padrão)
                prioridade = max(prioridade, "alta", key=ORDEM_URGENCIA.get)
                db.atualizar_prioridade(ticket_id, prioridade)
                resposta = MSG_REFORCO.format(nome=vocativo, t=protocolo)
            else:
                ultima_resposta = (historico[-1]["resposta"] or "") if historico else ""
                resposta = (MSG_JA_EM_ATENDIMENTO_CURTA if ultima_resposta.startswith(("Pode deixar", "Anotado"))
                            else MSG_JA_EM_ATENDIMENTO).format(nome=vocativo, t=protocolo, prazo=prazo)
            resultado.update(urgencia=prioridade, setor=aberto["setor"], tipo=aberto["tipo"],
                             motivo_transbordo=motivo or "continuacao", resposta=resposta,
                             status="encaminhado_comercial" if aberto["tipo"] == "oportunidade" else "transbordo_humano")
            db.anexar_ao_chamado(ticket_id, texto or "(vazia)", prioridade)
            etapa("Continuidade", f"Protocolo {protocolo} já tem um chamado aberto: mensagem anexada a ele, "
                                  "sem abrir outro", "regra")
    elif resultado.get("status") == "respondido_ia" and protocolo_aberto:
        # a IA respondeu, mas há um atendente a caminho: ele precisa ver o que mais foi conversado
        db.anexar_ao_chamado(protocolo_aberto["id"], f"{texto} (respondido pela IA)", protocolo_aberto["prioridade"])
        resultado["resposta"] = resultado["resposta"].removesuffix(FECHO) + (
            f"\n\nSeu atendimento com a equipe continua aberto (protocolo {protocolo}); "
            "se isso já resolver, é só me avisar.")
        etapa("Continuidade", f"Mensagem também anexada ao chamado aberto do protocolo {protocolo}", "regra")
    elif resultado.get("status") == "respondido_ia" and triado:
        resultado["resposta"] = (resultado["resposta"].removesuffix(FECHO)
                                 + "\n\nIsso resolve? Se ainda preferir falar com um atendente, é só me dizer.")

    # mensagem do encaminhamento: acolhimento + pergunta pela IA; protocolo e prazo por regra
    conv_ticket = None
    if "_ticket" in resultado and chave_msg in SITUACOES and texto:
        conv_ticket = conversar(chave_msg, texto, nome, historico)

    resultado["tempo_ms"] = int((time.perf_counter() - t0) * 1000)
    resultado["motor"] = motor
    # registro
    if novo_protocolo and resultado.get("resposta"):
        resultado["resposta"] = _com_protocolo(resultado["resposta"], protocolo)
    atendimento_id = db.salvar_atendimento({
        **resultado, "canal": canal, "cliente_nome": nome, "cliente_telefone": telefone, "mensagem": mensagem_cliente or "(vazia)",
        "protocolo": protocolo,
    })
    if "_ticket" in resultado:
        prioridade, rotulo, resumo, sugestao, setor, tipo, msg = resultado.pop("_ticket")
        resumo = f"Protocolo: {protocolo}\n{resumo}"
        ticket_id = db.criar_ticket(atendimento_id, prioridade, rotulo, resumo, sugestao, setor, tipo, protocolo)
        if conv_ticket:
            fato = FATOS[chave_msg].format(t=protocolo, prazo=PRAZO[prioridade])
            resultado["resposta"] = " ".join(filter(None, [conv_ticket[0], fato, conv_ticket[1]]))
            etapa("Mensagem ao cliente", "Acolhimento e pergunta escritos pela IA; protocolo e prazo pela regra", "ia")
        else:
            resultado["resposta"] = msg.format(t=protocolo, nome=vocativo, prazo=PRAZO[prioridade])
        nome_tipo = "Oportunidade comercial" if tipo == "oportunidade" else "Chamado"
        etapa(nome_tipo, f"{nome_tipo} do protocolo {protocolo} → setor {setor} (prioridade {prioridade})", "regra")
        db.atualizar_resposta(atendimento_id, resultado["resposta"])
    # Sem nome e com chamado aberto: pergunta o nome junto com a transferência, para o atendente saber com
    # quem vai falar. Se o cliente responder outra coisa, pergunta mais uma vez (no máximo duas por conversa).
    pedidos_nome = sum(PERGUNTA_NOME_MARCA in normalizar(h["resposta"] or "") for h in historico)
    if (not nome and ticket_id and pedidos_nome < 2 and resultado.get("resposta")
            and PERGUNTA_NOME_MARCA not in normalizar(resultado["resposta"])):
        pergunta = PERGUNTA_NOME if pedidos_nome == 0 else "Só para eu anotar no atendimento: qual é o seu nome?"
        resultado["resposta"] = f"{resultado['resposta'].removesuffix(' Consigo te ajudar em algo mais?')}\n\n{pergunta}"
        db.atualizar_resposta(atendimento_id, resultado["resposta"])
        etapa("Nome do cliente", "Cliente sem nome → pergunta o nome junto com a transferência", "regra")
    # o protocolo é informado uma única vez na conversa: se já foi dito antes, não repete
    sem_repeticao = sem_protocolo_repetido(resultado.get("resposta"), protocolo, historico)
    if sem_repeticao != resultado.get("resposta"):
        resultado["resposta"] = sem_repeticao
        db.atualizar_resposta(atendimento_id, sem_repeticao)
    etapa("Registro", f"Atendimento #{atendimento_id} salvo no SQLite", "regra")

    return {**resultado, "atendimento_id": atendimento_id, "ticket_id": ticket_id, "protocolo": protocolo,
            "etapas": etapas}
