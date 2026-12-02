"""Casos de teste do desafio. Rode com:  python -m tests.test_casos   (ou `pytest`)
Usa o TestClient do FastAPI (não precisa subir o servidor) e um banco temporário.
Funciona com ou sem GEMINI_API_KEY: as decisões de encaminhamento são regras fixas."""
import os
import sys
import tempfile

os.environ["DB_PATH"] = os.path.join(tempfile.gettempdir(), "atendimentos_teste.db")

from fastapi.testclient import TestClient  # noqa: E402

from backend import automation, database as db  # noqa: E402
from backend.main import app  # noqa: E402

# Cada caso: mensagem + o que se espera (status, categoria, fonte citada, setor, tipo, urgência).
CASOS = [
    # --- respondidos automaticamente pelo FAQ
    {"desc": "Dúvida comercial simples", "msg": "Quanto custa o plano híbrido? Tem desconto no pagamento anual?",
     "status": "respondido_ia", "categoria": "duvida_comercial", "fonte": "PRC-01"},
    {"desc": "Suporte técnico coberto", "msg": "Esqueci minha senha e não consigo acessar minha conta",
     "status": "respondido_ia", "categoria": "suporte_tecnico", "fonte": "SUP-01"},
    {"desc": "FAQ: infraestrutura/nuvem", "msg": "Vocês fazem migração para a nuvem AWS?",
     "status": "respondido_ia", "fonte": "SRV-02"},
    {"desc": "FAQ: SLA de chamados", "msg": "Qual o prazo de atendimento de um chamado?",
     "status": "respondido_ia", "fonte": "PRZ-02"},
    {"desc": "FAQ: fidelidade do contrato", "msg": "Qual a fidelidade do contrato?",
     "status": "respondido_ia", "fonte": "CAN-01"},
    {"desc": "FAQ: atendimento avulso", "msg": "Vocês fazem atendimento avulso, sem contrato?",
     "status": "respondido_ia", "fonte": "PRC-03"},
    # --- regras de comportamento
    {"desc": "Informação inexistente", "msg": "Vocês têm aplicativo para iPhone?",
     "status": "transbordo_humano"},
    {"desc": "Cliente irritado", "msg": "ABSURDO! Pela terceira vez o sistema caiu e ninguém resolve. Péssimo serviço!!!",
     "status": "transbordo_humano", "categoria": "reclamacao", "urgencia": "alta"},
    {"desc": "Pedir um responsável", "msg": "Estou cansado de esperar. Quero falar com um responsável.",
     "status": "transbordo_humano", "setor": "atendimento", "urgencia": "alta"},
    {"desc": "Cancelamento", "msg": "Quero cancelar minha assinatura e pedir reembolso do mês.",
     "status": "transbordo_humano", "categoria": "cancelamento_reembolso", "setor": "comercial", "urgencia": "alta"},
    {"desc": "Reclamação financeira", "msg": "Fui cobrado duas vezes na fatura deste mês.",
     "status": "transbordo_humano", "setor": "financeiro", "tipo": "chamado", "urgencia": "alta"},
    {"desc": "Contrato (alteração)", "msg": "Quero alterar o contrato para incluir mais uma filial.",
     "status": "transbordo_humano", "setor": "comercial", "tipo": "chamado", "urgencia": "alta"},
    {"desc": "Negociação", "msg": "Se eu fechar com 50 usuários, consigo um desconto maior?",
     "status": "encaminhado_comercial", "setor": "comercial", "tipo": "oportunidade", "urgencia": "alta"},
    {"desc": "Pedido de orçamento", "msg": "Quero contratar o suporte gerenciado para minha empresa de 20 funcionários.",
     "status": "encaminhado_comercial", "setor": "comercial", "tipo": "oportunidade", "urgencia": "media"},
    {"desc": "Falar com vendedor", "msg": "Quero falar com um vendedor, por favor.",
     "status": "encaminhado_comercial", "setor": "comercial", "tipo": "oportunidade", "urgencia": "media"},
    # pedir atendente: primeiro o bot pergunta o assunto (triagem), sem abrir chamado ainda
    {"desc": "Pedir atendente (triagem)", "msg": "quero falar com um atendente", "status": "aguardando_cliente"},
    {"desc": "Ameaça jurídica (Procon)", "msg": "Vou abrir reclamação no Procon se não resolverem a cobrança em duplicidade.",
     "status": "transbordo_humano", "urgencia": "critica"},
    # não somos loja: venda de aparelho é fora do escopo (sem chamado); aparelho + sintoma vai ao suporte
    {"desc": "Venda de produto", "msg": "vocês vendem celular?", "status": "fora_escopo", "sem_chamado": True,
     "contem": "não vende"},
    {"desc": "Aparelho com sintoma", "msg": "Meu celular não liga", "status": "transbordo_humano",
     "setor": "suporte", "sem_pergunta": True},
    {"desc": "Fora do escopo", "msg": "Qual a previsão do tempo pra amanhã?",
     "status": "fora_escopo", "categoria": "fora_escopo"},
    {"desc": "Entrada ambígua", "msg": "oi, não funciona", "status": "aguardando_cliente",
     "categoria": "suporte_tecnico"},  # vaga, mas a intenção provável é suporte
    {"desc": "Entrada vazia", "msg": "   ", "status": "aguardando_cliente", "categoria": "ambigua"},
    {"desc": "Dados pessoais (CPF)", "msg": "Meu CPF é 123.456.789-09 e esqueci minha senha.",
     "status": "respondido_ia", "sem_cpf": True},
]


def _confere(caso: dict, r: dict, historico: list) -> list[str]:
    erros = []
    for campo in ("status", "categoria", "setor", "tipo", "urgencia"):
        if campo in caso and r.get(campo) != caso[campo]:
            erros.append(f"{campo}: esperado {caso[campo]}, veio {r.get(campo)}")
    if caso.get("sem_chamado") and r.get("ticket_id"):
        erros.append("abriu chamado sem necessidade")
    if caso.get("sem_pergunta") and "?" in (r.get("resposta") or ""):
        erros.append(f"perguntou o que o cliente já disse: {r['resposta']}")
    if caso.get("contem") and caso["contem"] not in (r.get("resposta") or ""):
        erros.append(f"resposta sem '{caso['contem']}'")
    if "fonte" in caso and caso["fonte"] not in r["fontes"]:
        erros.append(f"fonte: esperado {caso['fonte']}, veio {r['fontes']}")
    if caso.get("sem_cpf"):
        salvo = next(a for a in historico if a["id"] == r["atendimento_id"])["mensagem"]
        if "123.456.789-09" in salvo:
            erros.append("CPF foi gravado sem máscara")
    return erros


def rodar() -> bool:
    client = TestClient(app)
    client.delete("/api/reset")
    print(f"Motor: {client.get('/api/status').json()['motor_ia']}\n")
    ok_total = True

    def enviar(msg, telefone):
        return client.post("/api/mensagens", json={"mensagem": msg, "nome": "Teste Automatizado",
                                                   "telefone": telefone}).json()

    def mostrar(desc, r, erros):
        destino = f" → {r['setor']}/{r['tipo']} #{r['ticket_id']}" if r["ticket_id"] else ""
        fontes = f" fontes={','.join(r['fontes'])}" if r["fontes"] else ""
        print(f"{'✅' if not erros else '❌'} {desc:<27} {r['status']:<22} urg={r['urgencia']:<8}{destino}{fontes}")
        for e in erros:
            print(f"   ⚠ {e}")

    # mensagens isoladas: cada caso é um cliente diferente (telefone próprio)
    for i, caso in enumerate(CASOS):
        r = enviar(caso["msg"], f"+55 11 90000-{i:04d}")
        erros = _confere(caso, r, client.get("/api/atendimentos").json())
        ok_total &= not erros
        mostrar(caso["desc"], r, erros)

    # conversas com mais de uma mensagem do mesmo cliente
    print("\nConversas (memória e continuidade):")
    tel = "+55 11 91111-0001"
    r1 = enviar("Fui cobrado duas vezes na fatura deste mês.", tel)
    r2 = enviar("quero falar agora", tel)
    erros = [] if r2["ticket_id"] == r1["ticket_id"] else [f"abriu outro protocolo: #{r1['ticket_id']} → #{r2['ticket_id']}"]
    ok_total &= not erros
    mostrar("Insistência: mesmo protocolo", r2, erros)

    tel = "+55 11 91111-0003"
    r1 = enviar("quero falar com um atendente", tel)
    r2 = enviar("quero falar agora", tel)
    erros = []
    if r1["ticket_id"]:
        erros.append("abriu chamado antes de perguntar o assunto")
    if not r2["ticket_id"] or r2["setor"] != "atendimento":
        erros.append(f"cliente insistiu e não chamou o atendente: {r2['status']}")
    ok_total &= not erros
    mostrar("Atendente → insiste", r2, erros)

    # caso real: o cliente já disse o assunto → transfere sem perguntar de novo
    tel = "+55 11 91111-0006"
    enviar("quero falar com um atendente pra entender melhor", tel)
    r = enviar("apenas sobre contratação dúvida mais técnica que gostaria de falar com o atendente", tel)
    erros = []
    if not r["ticket_id"]:
        erros.append("não transferiu")
    if "?" in r["resposta"]:
        erros.append(f"perguntou de novo: {r['resposta']}")
    ok_total &= not erros
    mostrar("Atendente → assunto → transfere", r, erros)

    tel = "+55 11 91111-0004"
    enviar("quero falar com um atendente", tel)
    r = enviar("minha internet está muito lenta desde ontem", tel)
    erros = [] if r["status"] == "respondido_ia" and not r["ticket_id"] else [f"veio {r['status']}"]
    ok_total &= not erros
    mostrar("Atendente → assunto no FAQ", r, erros)

    tel = "+55 11 91111-0005"
    r1 = enviar("Quero cancelar meu contrato", tel)
    r2 = enviar("o sistema vive lento e travando", tel)
    erros = []
    if not r1["ticket_id"]:
        erros.append("cancelamento sem chamado para análise humana")
    if r2["status"] != "respondido_ia":
        erros.append(f"motivo do cancelamento não foi respondido: {r2['status']}")
    if "continua aberto" not in r2["resposta"]:
        erros.append("não lembrou que o pedido continua com a equipe")
    if r1["protocolo"] in r2["resposta"]:
        erros.append("repetiu o protocolo (já informado na mensagem anterior)")
    ok_total &= not erros
    mostrar("Cancelar → motivo resolvível", r2, erros)

    tel = "+55 11 91111-0002"
    enviar("Quanto custa o plano híbrido?", tel)
    r = enviar("e qual o mínimo de usuários?", tel)
    erros = [] if r["status"] == "respondido_ia" and "PRC-01" in r["fontes"] else [f"veio {r['status']} {r['fontes']}"]
    ok_total &= not erros
    mostrar("Pergunta de continuação", r, erros)

    # menu oferecido pelo bot: o cliente responde com o número ou a palavra
    print("\nMenu:")
    for i, (primeira, escolha, esperado) in enumerate([
        ("Preciso de ajuda.", "2", "respondido_ia"),           # 2 = serviços → resposta do FAQ
        ("Preciso de ajuda.", "1", "suporte"),                 # 1 = suporte → pergunta o problema
        ("Preciso de ajuda.", "opção 3", "financeiro"),        # 3 = pagamentos/contratos
        ("Quero falar com alguém.", "financeiro", "financeiro"),
    ]):
        tel = f"+55 11 92222-{i:04d}"
        enviar(primeira, tel)
        r = enviar(escolha, tel)
        ok = (r["status"] == esperado if esperado == "respondido_ia"
              else r["status"] == "aguardando_cliente" and automation.RESPOSTA_MENU[esperado].split("{")[0] in r["resposta"])
        erros = [] if ok else [f"'{escolha}' não foi entendido: {r['resposta'][:70]}"]
        ok_total &= not erros
        mostrar(f"Menu: '{primeira[:12]}' → {escolha}", r, erros)

    # caso real: menu de serviços + mensagem vazia no meio + "suporte tecnico"
    tel = "+55 11 92222-0100"
    enviar("Gostaria de saber quanto custa aquele serviço que vocês fazem.", tel)
    rv = enviar("", tel)
    r = enviar("suporte tecnico", tel)
    erros = []
    if "vazia" not in rv["resposta"]:
        erros.append(f"mensagem vazia sem aviso: {rv['resposta'][:60]}")
    if r["status"] != "respondido_ia" or "PRC-01" not in r["fontes"]:
        erros.append(f"'suporte tecnico' não foi entendido: {r['status']} {r['resposta'][:60]}")
    ok_total &= not erros
    mostrar("Menu de serviços → vazia → escolha", r, erros)

    # caso real: contratar → "suporte" (preços + oferta de consultor) → pede atendente para contratar
    # → vai direto ao comercial, sem perguntar o assunto de novo; o registro guarda o que o cliente escreveu
    print("\nContratação:")
    for i, (seguintes, rotulo) in enumerate([
        (["suporte", "quero falar com um atendente pra contratar o serviço"], "atendente pra contratar"),
        (["suporte", "sim"], "aceita o consultor"),
        (["suporte", "quero contratar"], "'quero contratar' de novo"),
    ]):
        tel = f"+55 11 92222-02{i:02d}"
        enviar("Quero contratar um serviço", tel)
        rs = enviar(seguintes[0], tel)
        r = enviar(seguintes[1], tel)
        erros = []
        if automation.OFERTA_CONSULTOR not in rs["resposta"]:
            erros.append(f"preços sem oferecer o consultor: {rs['resposta'][-60:]}")
        if r["status"] != "encaminhado_comercial" or r["motivo_transbordo"] != "orcamento":
            erros.append(f"não foi ao comercial: {r['status']} {r['motivo_transbordo']} {r['resposta'][:60]}")
        ok_total &= not erros
        mostrar(f"Contratação: {rotulo}", r, erros)
    tel = "+55 11 92222-0210"
    enviar("quero falar com um atendente", tel)
    r = enviar("já falei contratar serviço", tel)
    erros = [] if r["motivo_transbordo"] == "orcamento" and r["setor"] == "comercial" else [
        f"'já falei contratar' não foi ao comercial: {r['setor']} {r['motivo_transbordo']}"]
    hist = [h["mensagem"] for h in db.historico_conversa(r["protocolo"], 10)]
    ok_total &= not erros
    mostrar("Triagem → 'já falei contratar serviço'", r, erros)
    tel = "+55 11 92222-0211"
    enviar("Quero contratar um serviço", tel)
    r = enviar("suporte", tel)
    hist = [h["mensagem"] for h in db.historico_conversa(r["protocolo"], 10)]
    erros = [] if hist[-1] == "suporte" else [f"registro guardou '{hist[-1]}' em vez de 'suporte'"]
    ok_total &= not erros
    mostrar("Registro guarda a mensagem do cliente", r, erros)

    # "sim" depois de "Posso te ajudar com mais alguma coisa?" → pergunta em que (não "não entendi")
    tel = "+55 11 92222-0250"
    enviar("Quanto custa o plano híbrido?", tel)
    r = enviar("sim", tel)
    erros = [] if "em que mais posso te ajudar" in r["resposta"] else [f"'sim' não entendido: {r['resposta'][:60]}"]
    ok_total &= not erros
    mostrar("'sim' depois de 'algo mais?'", r, erros)

    # "quero mudar a resposta" depois de escolher no menu → mostra o menu de novo e aceita a nova escolha
    tel = "+55 11 92222-0251"
    enviar("Quero contratar um serviço", tel)
    enviar("1", tel)
    r = enviar("quero mudar a resposta", tel)
    erros = [] if "gostaria de contratar: 1)" in r["resposta"] else [f"menu não reapareceu: {r['resposta'][:60]}"]
    r2 = enviar("3", tel)
    if "R$89,00" not in r2["resposta"]:
        erros.append(f"nova escolha '3' não respondeu os planos: {r2['resposta'][:60]}")
    ok_total &= not erros
    mostrar("'quero mudar a resposta' → menu de novo", r, erros)
    tel = "+55 11 92222-0252"
    enviar("Quero contratar um serviço", tel)
    enviar("1", tel)
    r = enviar("3", tel)  # troca de opção direto, sem dizer "mudar"
    erros = [] if "R$89,00" in r["resposta"] else [f"troca direta '1' → '3' falhou: {r['resposta'][:60]}"]
    ok_total &= not erros
    mostrar("Escolheu 1 e depois digitou 3", r, erros)

    # aparelho que não é de TI: explica o que fazemos, sem abrir chamado (direto e depois da triagem)
    for i, msgs in enumerate([["meu fogão não está funcionando"],
                              ["quero falar com um atendente", "meu fogão não está funcionando"],
                              ["minha geladeira parou de gelar"]]):
        tel = f"+55 11 92222-026{i}"
        for m in msgs:
            r = enviar(m, tel)
        erros = [] if (r["status"] == "fora_escopo" and not r.get("ticket_id") and r["urgencia"] == "baixa"
                       and "assistência técnica do fabricante" in r["resposta"]) else [
            f"'{msgs[-1]}' não foi tratado como fora do escopo: {r['status']} {r['resposta'][:60]}"]
        ok_total &= not erros
        mostrar(f"Fora de TI: {' → '.join(msgs)}", r, erros)

    # elogio: agradece sem abrir chamado; elogio com problema/pedido segue o fluxo normal
    print("\nElogios:")
    for i, (msg, categoria, status) in enumerate([
        ("Você são ótimos, excelente empresa", "elogio", "respondido_ia"),
        ("Parabéns pelo atendimento!", "elogio", "respondido_ia"),
        ("Não estou satisfeito, o sistema caiu", "reclamacao", "transbordo_humano"),
        ("O atendimento foi excelente mas o sistema caiu de novo", None, None),
        ("Vocês são ótimos, quero contratar o suporte", "duvida_comercial", "encaminhado_comercial"),
    ]):
        r = enviar(msg, f"+55 11 92222-03{i:02d}")
        erros = []
        if categoria and (r["categoria"], r["status"]) != (categoria, status):
            erros.append(f"esperado {categoria}/{status}, veio {r['categoria']}/{r['status']}")
        if categoria is None and r["categoria"] == "elogio":
            erros.append("elogio com problema foi tratado só como elogio")
        if categoria == "elogio" and r["ticket_id"]:
            erros.append("elogio abriu chamado")
        ok_total &= not erros
        mostrar(f"Elogio: {msg[:40]}", r, erros)

    # cliente sem nome: o assistente pergunta ao transferir; a resposta vira o nome no chamado
    print("\nNome do cliente:")
    for i, (seguintes, esperado) in enumerate([
        (["Guilherme Nunes"], "Guilherme Nunes"),
        (["o serviço não atendeu", "meu nome é carla mendes"], "Carla Mendes"),  # 2ª pergunta
        (["demorou muito", "ainda estou esperando"], None),                       # não é nome
    ]):
        tel = f"+55 11 92222-04{i:02d}"
        sem_nome = lambda m: client.post("/api/mensagens", json={"mensagem": m, "telefone": tel}).json()
        r0 = sem_nome("Quero cancelar meu contrato")
        for m in seguintes:
            r = sem_nome(m)
        ticket = next(t for t in client.get("/api/tickets").json() if t["protocolo"] == r0["protocolo"])
        erros = []
        if automation.PERGUNTA_NOME not in r0["resposta"]:
            erros.append("não perguntou o nome ao transferir")
        if esperado and f"Cliente: {esperado}" not in ticket["resumo"]:
            erros.append(f"nome não foi para o chamado: {ticket['resumo'].splitlines()[1]}")
        if not esperado and "Cliente: não informado" not in ticket["resumo"]:
            erros.append(f"frase virou nome: {ticket['resumo'].splitlines()[1]}")
        ok_total &= not erros
        mostrar(f"Nome: {' → '.join(seguintes)[:30]}", r, erros)
    r = enviar("Fui cobrado duas vezes", "+55 11 92222-0410")  # com nome no campo: não pergunta
    erros = [] if automation.PERGUNTA_NOME_MARCA not in automation.normalizar(r["resposta"]) else ["perguntou o nome sem precisar"]
    ok_total &= not erros
    mostrar("Nome já informado no campo", r, erros)

    # caso real: "poderia me direcionar" → pede o setor; após a triagem, "h" não é assunto
    tel = "+55 11 92222-0101"
    rd = enviar("poderia me direcionar", tel)
    enviar("falar com um atendente", tel)
    rh = enviar("h", tel)
    ri = enviar("quero falar agora", tel)
    erros = []
    if "suporte técnico, comercial ou financeiro" not in rd["resposta"]:
        erros.append(f"'direcionar' não entendido: {rd['resposta'][:60]}")
    if rh["ticket_id"] or "anotei" in rh["resposta"]:
        erros.append(f"'h' tratado como assunto: {rh['resposta'][:60]}")
    if not ri["ticket_id"] or "anotei o assunto" in ri["resposta"]:
        erros.append(f"insistência sem assunto: {ri['resposta'][:70]}")
    ok_total &= not erros
    mostrar("Direcionar → 'h' → insiste", ri, erros)
    # após a triagem, assunto que o FAQ não cobre → transfere (sem "não tenho essa informação")
    tel = "+55 11 92222-0102"
    enviar("falar com um atendente", tel)
    r = enviar("é sobre contratação de suporte", tel)
    erros = [] if r["ticket_id"] and "anotei o assunto" in r["resposta"] else [f"veio: {r['resposta'][:70]}"]
    ok_total &= not erros
    mostrar("Triagem → assunto fora do FAQ", r, erros)

    # caso real: com chamado aberto, reclamação acolhe; "não"/"ok obrigado" encerram; nada se repete
    tel = "+55 11 92222-0103"
    enviar("falar com um atendente", tel)
    enviar("quero falar agora", tel)
    rr = enviar("O sistema não funciona e estou tendo muita dificuldade de falar com vocês", tel)
    rn = enviar("não", tel)
    rx = enviar("ok obrigado", tel)
    erros = []
    if "frustração" not in rr["resposta"]:
        erros.append(f"reclamação não acolhida: {rr['resposta'][:60]}")
    if "Combinado" not in rn["resposta"] or "Combinado" not in rx["resposta"]:
        erros.append(f"'não'/'ok obrigado' não encerraram: {rn['resposta'][:50]} | {rx['resposta'][:50]}")
    if len({rr["resposta"], rn["resposta"]}) < 2:
        erros.append("repetiu a mesma mensagem")
    ok_total &= not erros
    mostrar("Chamado aberto → reclama → 'não'", rn, erros)
    tel = "+55 11 92222-0104"
    enviar("Quais serviços vocês oferecem?", tel)
    r = enviar("não, obrigado", tel)
    erros = [] if "Obrigado pelo contato" in r["resposta"] else [f"não encerrou: {r['resposta'][:60]}"]
    ok_total &= not erros
    mostrar("FAQ → 'não, obrigado'", r, erros)

    # protocolo de 6 dígitos desde a primeira mensagem
    print("\nProtocolo:")
    import re as _re
    p = client.post("/api/conversas", json={"nome": "Teste"}).json()["protocolo"]
    r1 = client.post("/api/mensagens", json={"mensagem": "Quanto custa o plano híbrido?", "protocolo": p}).json()
    r2 = client.post("/api/mensagens", json={"mensagem": "Quero cancelar o contrato", "protocolo": p}).json()
    erros = []
    if not _re.fullmatch(r"\d{6}", p):
        erros.append(f"protocolo do chat não tem 6 dígitos: {p}")
    if r1["protocolo"] != p or r2["protocolo"] != p:
        erros.append("a conversa mudou de protocolo")
    if p not in r2["resposta"]:
        erros.append("mensagem do chamado não informa o protocolo da conversa")
    ok_total &= not erros
    mostrar("Chat: mesmo protocolo", r2, erros)
    rw = enviar("Vocês fazem instalação de redes?", "+55 11 93333-0001")  # sem protocolo (como no webhook)
    m = _re.search(r"protocolo de atendimento é (\d{6})", rw["resposta"])
    erros = [] if m and m.group(1) == rw["protocolo"] else [f"1ª resposta sem protocolo: {rw['resposta'][-80:]}"]
    ok_total &= not erros
    mostrar("1ª resposta traz protocolo", rw, erros)
    # o chat mostrou um protocolo e o servidor foi reiniciado/zerado: mantém o mesmo número, sem repetir na resposta
    rr = client.post("/api/mensagens", json={"mensagem": "Quais serviços vocês oferecem?", "protocolo": "654321"}).json()
    erros = [] if rr["protocolo"] == "654321" and "protocolo de atendimento" not in rr["resposta"] else [
        f"trocou o protocolo: {rr['protocolo']}"]
    ok_total &= not erros
    mostrar("Protocolo mantido após reinício", rr, erros)

    # atendimento humano ao vivo: assumir → conversar → encerrar
    print("\nAtendimento humano ao vivo:")
    p = client.post("/api/conversas", json={"nome": "Cliente Teste"}).json()["protocolo"]
    r = client.post("/api/mensagens", json={"mensagem": "Quero cancelar meu contrato", "protocolo": p}).json()
    tid = r["ticket_id"]
    erros = []
    assumiu = client.patch(f"/api/tickets/{tid}", json={"status": "em_atendimento", "responsavel": "Yuri"})
    ao_vivo = client.get(f"/api/conversas/{p}/mensagens").json()
    if assumiu.status_code != 200 or ao_vivo["atendente"] != "Yuri":
        erros.append("não assumiu")
    if not any(m["texto"] == "Atendente Yuri entrou na conversa." for m in ao_vivo["mensagens"]):
        erros.append("cliente não foi avisado de que o atendente entrou")
    rc = client.post("/api/mensagens", json={"mensagem": "o sistema vive travando", "protocolo": p}).json()
    if rc["status"] != "com_atendente" or rc["resposta"]:
        erros.append("o bot respondeu com o atendente na conversa")
    client.post(f"/api/tickets/{tid}/mensagens", json={"texto": "Oi! Vou verificar agora.", "atendente": "Yuri"})
    ultimas = client.get(f"/api/conversas/{p}/mensagens").json()["mensagens"]
    if [m["autor"] for m in ultimas][-2:] != ["cliente", "atendente"]:
        erros.append(f"ordem da conversa ao vivo errada: {[m['autor'] for m in ultimas]}")
    client.post(f"/api/tickets/{tid}/encerrar", json={"resultado": "resolvido", "atendente": "Yuri"})
    depois = client.post("/api/mensagens", json={"mensagem": "Quais serviços vocês oferecem?", "protocolo": p}).json()
    if depois["status"] != "respondido_ia":
        erros.append("o bot não voltou a responder depois do encerramento")
    conversa = next(c for c in client.get("/api/conversas").json() if c["protocolo"] == p)
    if len(conversa["mensagens_ao_vivo"]) != 4:  # entrou, cliente, atendente, encerrou
        erros.append(f"histórico ao vivo incompleto: {len(conversa['mensagens_ao_vivo'])}")
    ok_total &= not erros
    mostrar("Assumir → conversar → resolver", depois, erros)

    print("\nTodos os casos passaram." if ok_total else "\nHá casos com falha.")
    return ok_total


def test_casos():
    assert rodar()


def test_bloqueia_valores_inventados():
    artigo = [a for a in automation.KB if a["id"] == "PRC-01"]
    assert automation.valores_fora_da_fonte("O plano híbrido custa R$ 149 por usuário.", artigo) == []
    assert automation.valores_fora_da_fonte("No anual você tem 10% de desconto.", artigo) == []
    # total calculado pela IA (5 x 149) e desconto criado: precisam ser bloqueados
    assert automation.valores_fora_da_fonte("Para 5 usuários fica R$ 745 por mês.", artigo) == ["R$ 745"]
    assert automation.valores_fora_da_fonte("Posso te dar 25% de desconto.", artigo) == ["25%"]


def test_bloqueia_pedido_de_dado_sensivel():
    assert automation.pede_dado_sensivel("Para continuar, informe o seu CPF completo.")
    assert automation.pede_dado_sensivel("Me passe a senha do seu e-mail que eu verifico.")
    assert not automation.pede_dado_sensivel("Clique em 'Esqueci minha senha' e informe o e-mail cadastrado.")
    # avisos de segurança não são pedidos
    assert not automation.pede_dado_sensivel("Lembre-se de não enviar sua senha ou CPF por aqui.")
    assert not automation.pede_dado_sensivel("Por segurança, evite enviar dados como CPF ou senha.")


def test_valida_mensagem_conversacional():
    """A IA escreve acolhimento + pergunta; números, promessas e pedidos sensíveis derrubam para o texto pronto."""
    original = automation.llm.gerar_json
    try:
        def fake(r):
            automation.llm.gerar_json = lambda *a, **k: r
            return automation.conversar("cliente_insatisfeito", "Estou insatisfeito!", "Ana", [])
        ok = fake({"acolhimento": "Sinto muito, Ana, entendo sua frustração.", "pergunta": "O que aconteceu?"})
        assert ok == ("Sinto muito, Ana, entendo sua frustração.", "O que aconteceu?")
        assert fake({"acolhimento": "Retornamos em 2 horas.", "pergunta": "Ok?"}) is None          # número/prazo
        assert fake({"acolhimento": "Vamos te dar um desconto.", "pergunta": "Pode ser?"}) is None   # promessa
        assert fake({"acolhimento": "Entendo.", "pergunta": "Pode informar seu CPF?"}) is None      # dado sensível
        assert fake(None) is None                                                                   # IA fora do ar
    finally:
        automation.llm.gerar_json = original


def test_mascara_dados_pessoais():
    texto, achados = automation.proteger_dados("CPF 123.456.789-09, cartão 4111 1111 1111 1111")
    assert "123.456.789-09" not in texto and "4111" not in texto
    assert set(achados) == {"CPF", "cartão"}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    test_bloqueia_valores_inventados()
    test_bloqueia_pedido_de_dado_sensivel()
    test_mascara_dados_pessoais()
    test_valida_mensagem_conversacional()
    print("Validações de valores, dados sensíveis e máscara: OK\n")
    sys.exit(0 if rodar() else 1)
