"""API FastAPI + servidor do frontend.
Rodar:  uvicorn backend.main:app --reload   →  http://localhost:8000
"""
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import RedirectResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from . import automation, database as db, llm  # noqa: E402

app = FastAPI(title="Dino Tech · Atendimento com IA", version="1.0")


@app.middleware("http")
async def sem_cache(request, call_next):
    """Páginas, scripts e estilos sempre na versão mais recente (evita tela antiga em cache do navegador)."""
    resposta = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resposta.headers["Cache-Control"] = "no-cache"
    return resposta
db.init_db()


class MensagemIn(BaseModel):
    mensagem: str = ""
    nome: str | None = None
    telefone: str | None = None
    canal: str = "whatsapp"
    protocolo: str | None = None  # protocolo da conversa (recebido em POST /api/conversas)


class ConversaIn(BaseModel):
    nome: str | None = None
    telefone: str | None = None
    canal: str = "whatsapp"


class TicketUpdate(BaseModel):
    status: str
    responsavel: str | None = None
    resposta_humana: str | None = None


@app.get("/api/status")
def status():
    if llm.disponivel():
        motor = f"Gemini ({llm.MODEL})"
    elif not llm.ativada():
        motor = "Regras (IA desativada no .env)"
    else:
        motor = "Regras (sem GEMINI_API_KEY)"
    return {"ok": True, "motor_ia": motor}


@app.post("/api/conversas")
def iniciar_conversa(c: ConversaIn):
    """Abre uma conversa e devolve o protocolo de 6 dígitos (o chat mostra já na primeira mensagem)."""
    return {"protocolo": db.nova_conversa(c.nome, c.telefone, c.canal)}


@app.post("/api/mensagens")
def receber_mensagem(m: MensagemIn):
    return automation.processar_mensagem(m.mensagem, m.nome, m.telefone, m.canal, m.protocolo)


@app.post("/webhook/whatsapp")
def webhook_whatsapp(payload: dict):
    """Aceita o formato do webhook da WhatsApp Cloud API (Meta) e reaproveita o mesmo pipeline."""
    try:
        value = payload["entry"][0]["changes"][0]["value"]
        msg = value["messages"][0]
        nome = value.get("contacts", [{}])[0].get("profile", {}).get("name")
        texto = msg.get("text", {}).get("body", "")
    except (KeyError, IndexError):
        raise HTTPException(400, "Payload fora do formato WhatsApp Cloud API")
    return automation.processar_mensagem(texto, nome, msg.get("from"), "whatsapp")


@app.get("/api/faq")
def faq():
    """FAQ público agrupado por seção: a mesma base que a IA consulta."""
    secoes: dict[str, list] = {}
    for art in automation.KB:
        secoes.setdefault(art["secao"], []).append(
            {"id": art["id"], "pergunta": art["pergunta"], "resposta": art["conteudo"]})
    return [{"secao": nome, "itens": itens} for nome, itens in secoes.items()]


@app.get("/api/atendimentos")
def atendimentos():
    """Todas as mensagens, uma por linha (usado na exportação CSV)."""
    return db.listar_atendimentos()


@app.get("/api/conversas")
def conversas():
    """Uma linha por protocolo, com a conversa completa e os chamados dentro."""
    return db.listar_conversas()


@app.get("/api/tickets")
def tickets(status: str | None = None):
    return db.listar_tickets(status)


@app.patch("/api/tickets/{ticket_id}")
def atualizar_ticket(ticket_id: int, u: TicketUpdate):
    if u.status not in ("aberto", "em_atendimento", "resolvido", "nao_resolvido"):
        raise HTTPException(400, "status inválido")
    t = db.obter_ticket(ticket_id)
    if not t:
        raise HTTPException(404, "ticket não encontrado")
    if u.status == "em_atendimento" and not (u.responsavel or "").strip():
        raise HTTPException(400, "informe o nome do atendente")
    db.atualizar_ticket(ticket_id, u.status, u.responsavel, u.resposta_humana)
    if u.status == "em_atendimento" and t["status"] != "em_atendimento" and t["protocolo"]:
        # o cliente vê no chat que uma pessoa assumiu
        db.adicionar_mensagem(t["protocolo"], "sistema", f"Atendente {u.responsavel.strip()} entrou na conversa.")
    return {"ok": True}


class MensagemAtendente(BaseModel):
    texto: str
    atendente: str


@app.post("/api/tickets/{ticket_id}/mensagens")
def mensagem_do_atendente(ticket_id: int, m: MensagemAtendente):
    """O atendente escreve para o cliente (o chat do cliente recebe em poucos segundos)."""
    t = db.obter_ticket(ticket_id)
    if not t or not t["protocolo"]:
        raise HTTPException(404, "ticket não encontrado")
    if t["status"] != "em_atendimento":
        raise HTTPException(400, "assuma o atendimento antes de escrever")
    if not m.texto.strip():
        raise HTTPException(400, "mensagem vazia")
    return {"id": db.adicionar_mensagem(t["protocolo"], "atendente", m.texto.strip(), m.atendente.strip())}


class Encerramento(BaseModel):
    resultado: str  # resolvido | nao_resolvido
    atendente: str
    observacao: str | None = None


@app.post("/api/tickets/{ticket_id}/encerrar")
def encerrar_atendimento(ticket_id: int, e: Encerramento):
    """Encerra o atendimento humano como resolvido ou não resolvido; o bot volta a responder o cliente."""
    t = db.obter_ticket(ticket_id)
    if not t:
        raise HTTPException(404, "ticket não encontrado")
    if e.resultado not in ("resolvido", "nao_resolvido"):
        raise HTTPException(400, "resultado inválido")
    db.atualizar_ticket(ticket_id, e.resultado, e.atendente, e.observacao)
    if t["protocolo"]:
        aviso = (f"{e.atendente} encerrou o atendimento. Obrigado pelo contato! Se precisar de algo mais, "
                 "é só chamar por aqui." if e.resultado == "resolvido" else
                 f"{e.atendente} encerrou esta etapa do atendimento, mas seu caso continua registrado "
                 f"(protocolo {t['protocolo']}) e a nossa equipe vai seguir acompanhando.")
        db.adicionar_mensagem(t["protocolo"], "sistema", aviso)
    return {"ok": True}


@app.get("/api/conversas/{protocolo}/mensagens")
def mensagens_ao_vivo(protocolo: str, depois: int = 0):
    """Novidades da conversa ao vivo (o chat do cliente consulta a cada poucos segundos)."""
    ativo = db.atendente_ativo(protocolo)
    return {"mensagens": db.mensagens_da_conversa(protocolo, depois),
            "atendente": ativo["responsavel"] if ativo else None}


@app.get("/api/metricas")
def metricas():
    return db.metricas()


@app.delete("/api/reset")
def reset():
    db.limpar_tudo()
    return {"ok": True}


@app.get("/")
def home():
    return RedirectResponse("/index.html")


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "frontend"), name="frontend")
