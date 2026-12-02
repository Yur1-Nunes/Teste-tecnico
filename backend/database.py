"""Camada de persistência (SQLite). Um arquivo, zero configuração."""
import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(os.getenv("DB_PATH") or Path(__file__).resolve().parent.parent / "data" / "atendimentos.db")


def _conn():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS atendimentos (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                criado_em       TEXT NOT NULL,
                canal           TEXT NOT NULL,
                cliente_nome    TEXT,
                cliente_telefone TEXT,
                mensagem        TEXT NOT NULL,
                categoria       TEXT NOT NULL,
                urgencia        TEXT NOT NULL,
                sentimento      TEXT,
                resposta        TEXT,
                status          TEXT NOT NULL,
                motivo_transbordo TEXT,
                fontes          TEXT,
                motor           TEXT,
                tempo_ms        INTEGER
            );
            CREATE TABLE IF NOT EXISTS tickets (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                atendimento_id  INTEGER NOT NULL REFERENCES atendimentos(id),
                criado_em       TEXT NOT NULL,
                atualizado_em   TEXT NOT NULL,
                status          TEXT NOT NULL DEFAULT 'aberto',
                prioridade      TEXT NOT NULL,
                motivo          TEXT NOT NULL,
                resumo          TEXT NOT NULL,
                resposta_sugerida TEXT,
                resposta_humana TEXT,
                responsavel     TEXT,
                setor           TEXT NOT NULL DEFAULT 'atendimento',
                tipo            TEXT NOT NULL DEFAULT 'chamado'
            );
            -- uma conversa = um protocolo de atendimento de 6 dígitos, informado ao cliente logo no início
            CREATE TABLE IF NOT EXISTS conversas (
                protocolo       TEXT PRIMARY KEY,
                criado_em       TEXT NOT NULL,
                canal           TEXT,
                cliente_nome    TEXT,
                cliente_telefone TEXT
            );
            -- conversa ao vivo com o atendente humano (e avisos do sistema: "entrou na conversa", "encerrou")
            CREATE TABLE IF NOT EXISTS mensagens (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                protocolo       TEXT NOT NULL,
                criado_em       TEXT NOT NULL,
                autor           TEXT NOT NULL,   -- cliente | atendente | sistema
                autor_nome      TEXT,
                texto           TEXT NOT NULL
            );
            """
        )
        # migração de bancos criados antes das colunas novas
        colunas = {r["name"] for r in c.execute("PRAGMA table_info(tickets)")}
        if "setor" not in colunas:
            c.execute("ALTER TABLE tickets ADD COLUMN setor TEXT NOT NULL DEFAULT 'atendimento'")
        if "tipo" not in colunas:
            c.execute("ALTER TABLE tickets ADD COLUMN tipo TEXT NOT NULL DEFAULT 'chamado'")
        if "protocolo" not in colunas:
            c.execute("ALTER TABLE tickets ADD COLUMN protocolo TEXT")
        if "protocolo" not in {r["name"] for r in c.execute("PRAGMA table_info(atendimentos)")}:
            c.execute("ALTER TABLE atendimentos ADD COLUMN protocolo TEXT")


def _now():
    return datetime.now().isoformat(timespec="seconds")


def salvar_atendimento(d: dict) -> int:
    with _conn() as c:
        cur = c.execute(
            """INSERT INTO atendimentos (criado_em, canal, cliente_nome, cliente_telefone, mensagem,
               categoria, urgencia, sentimento, resposta, status, motivo_transbordo, fontes, motor, tempo_ms,
               protocolo)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                _now(), d["canal"], d.get("cliente_nome"), d.get("cliente_telefone"), d["mensagem"],
                d["categoria"], d["urgencia"], d.get("sentimento"), d.get("resposta"), d["status"],
                d.get("motivo_transbordo"), json.dumps(d.get("fontes", [])), d.get("motor"), d.get("tempo_ms"),
                d.get("protocolo"),
            ),
        )
        return cur.lastrowid


def criar_ticket(atendimento_id: int, prioridade: str, motivo: str, resumo: str, resposta_sugerida: str | None,
                 setor: str = "atendimento", tipo: str = "chamado", protocolo: str | None = None) -> int:
    """tipo: 'chamado' (atendimento humano) ou 'oportunidade' (lead para o comercial)."""
    with _conn() as c:
        cur = c.execute(
            """INSERT INTO tickets (atendimento_id, criado_em, atualizado_em, prioridade, motivo, resumo,
               resposta_sugerida, setor, tipo, protocolo) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (atendimento_id, _now(), _now(), prioridade, motivo, resumo, resposta_sugerida, setor, tipo, protocolo),
        )
        return cur.lastrowid


# ------------------------------------------------------------------ protocolo (conversa)

def nova_conversa(nome: str | None = None, telefone: str | None = None, canal: str = "whatsapp",
                  protocolo: str | None = None) -> str:
    """Abre uma conversa e devolve um protocolo de 6 dígitos que ainda não foi usado.
    Se `protocolo` for informado (ex.: o chat já mostrou o número antes de o servidor reiniciar), usa ele."""
    import secrets
    with _conn() as c:
        while not protocolo or c.execute("SELECT 1 FROM conversas WHERE protocolo=?", (protocolo,)).fetchone():
            protocolo = str(secrets.randbelow(900000) + 100000)  # 100000 a 999999
        c.execute("INSERT INTO conversas (protocolo, criado_em, canal, cliente_nome, cliente_telefone) "
                  "VALUES (?,?,?,?,?)", (protocolo, _now(), canal, nome, telefone))
    return protocolo


def conversa_existe(protocolo: str | None) -> bool:
    if not protocolo:
        return False
    with _conn() as c:
        return c.execute("SELECT 1 FROM conversas WHERE protocolo=?", (protocolo,)).fetchone() is not None


def nome_da_conversa(protocolo: str | None) -> str | None:
    """Nome do cliente guardado na conversa (informado no chat ou respondido ao assistente)."""
    if not protocolo:
        return None
    with _conn() as c:
        r = c.execute("SELECT cliente_nome FROM conversas WHERE protocolo=?", (protocolo,)).fetchone()
    return (r["cliente_nome"] or None) if r else None


def definir_nome(protocolo: str, nome: str):
    """Grava o nome do cliente na conversa, nas mensagens já registradas e nos chamados dela."""
    with _conn() as c:
        c.execute("UPDATE conversas SET cliente_nome=? WHERE protocolo=?", (nome, protocolo))
        c.execute("UPDATE atendimentos SET cliente_nome=? WHERE protocolo=? AND (cliente_nome IS NULL OR "
                  "cliente_nome='')", (nome, protocolo))
        c.execute("UPDATE tickets SET resumo=replace(resumo, 'Cliente: não informado', ?), atualizado_em=? "
                  "WHERE protocolo=?", (f"Cliente: {nome}", _now(), protocolo))


def protocolo_recente(telefone: str | None, minutos: int = 240) -> str | None:
    """Protocolo da conversa mais recente deste telefone (ex.: mensagens que chegam pelo webhook)."""
    if not telefone:
        return None
    with _conn() as c:
        r = c.execute("""SELECT protocolo FROM atendimentos WHERE cliente_telefone=? AND protocolo IS NOT NULL
                         AND criado_em >= ? ORDER BY id DESC LIMIT 1""", (telefone, _desde(minutos))).fetchone()
        if not r:
            r = c.execute("""SELECT protocolo FROM conversas WHERE cliente_telefone=? AND criado_em >= ?
                             ORDER BY criado_em DESC LIMIT 1""", (telefone, _desde(minutos))).fetchone()
    return r["protocolo"] if r else None


def atualizar_resposta(atendimento_id: int, resposta: str):
    with _conn() as c:
        c.execute("UPDATE atendimentos SET resposta=? WHERE id=?", (resposta, atendimento_id))


def _desde(minutos: int) -> str:
    return (datetime.now() - timedelta(minutes=minutos)).isoformat(timespec="seconds")


def historico_conversa(protocolo: str | None, limite: int = 4) -> list[dict]:
    """Últimas trocas da conversa (memória), da mais antiga para a mais recente."""
    if not protocolo:
        return []
    with _conn() as c:
        rows = c.execute("""SELECT mensagem, resposta FROM atendimentos WHERE protocolo=?
                            ORDER BY id DESC LIMIT ?""", (protocolo, limite)).fetchall()
    return [dict(r) for r in rows][::-1]


def houve_triagem(protocolo: str | None) -> bool:
    """O bot já perguntou o assunto antes de chamar um atendente nesta conversa?"""
    if not protocolo:
        return False
    with _conn() as c:
        return c.execute("SELECT 1 FROM atendimentos WHERE protocolo=? AND motivo_transbordo='triagem_atendente'",
                         (protocolo,)).fetchone() is not None


def chamado_aberto_da_conversa(protocolo: str | None) -> dict | None:
    """Chamado/oportunidade ainda não resolvido desta conversa."""
    if not protocolo:
        return None
    with _conn() as c:
        r = c.execute("""SELECT * FROM tickets WHERE protocolo = ? AND status != 'resolvido'
                         ORDER BY id DESC LIMIT 1""", (protocolo,)).fetchone()
    return dict(r) if r else None


# ------------------------------------------------------------------ atendimento humano ao vivo

def adicionar_mensagem(protocolo: str, autor: str, texto: str, autor_nome: str | None = None) -> int:
    with _conn() as c:
        return c.execute("INSERT INTO mensagens (protocolo, criado_em, autor, autor_nome, texto) VALUES (?,?,?,?,?)",
                         (protocolo, _now(), autor, autor_nome, texto)).lastrowid


def mensagens_da_conversa(protocolo: str, depois: int = 0) -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM mensagens WHERE protocolo=? AND id>? ORDER BY id",
                                           (protocolo, depois)).fetchall()]


def atendente_ativo(protocolo: str | None) -> dict | None:
    """Chamado desta conversa que está sendo atendido agora por uma pessoa (o bot fica em silêncio)."""
    if not protocolo:
        return None
    with _conn() as c:
        r = c.execute("""SELECT * FROM tickets WHERE protocolo=? AND status='em_atendimento'
                         ORDER BY id DESC LIMIT 1""", (protocolo,)).fetchone()
    return dict(r) if r else None


def obter_ticket(ticket_id: int) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
    return dict(r) if r else None


def atualizar_prioridade(ticket_id: int, prioridade: str):
    with _conn() as c:
        c.execute("UPDATE tickets SET prioridade=?, atualizado_em=? WHERE id=?", (prioridade, _now(), ticket_id))


def anexar_ao_chamado(ticket_id: int, mensagem: str, prioridade: str):
    """Acrescenta a nova mensagem do cliente ao resumo do chamado (sem abrir outro protocolo)."""
    with _conn() as c:
        c.execute(
            """UPDATE tickets SET resumo = resumo || ?, prioridade = ?, atualizado_em = ? WHERE id = ?""",
            (f"\nNova mensagem ({datetime.now():%H:%M}): {mensagem}", prioridade, _now(), ticket_id))


def listar_atendimentos(limite: int = 500) -> list[dict]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM atendimentos ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["fontes"] = json.loads(d["fontes"] or "[]")
        out.append(d)
    return out


ORDEM_URGENCIA = {"baixa": 0, "media": 1, "alta": 2, "critica": 3}


def listar_conversas(limite: int = 300) -> list[dict]:
    """Uma linha por protocolo, com todas as mensagens e chamados da conversa dentro dela."""
    with _conn() as c:
        msgs = [dict(r) for r in c.execute("SELECT * FROM atendimentos ORDER BY id").fetchall()]
        tks = [dict(r) for r in c.execute("SELECT * FROM tickets ORDER BY id").fetchall()]
        ao_vivo = [dict(r) for r in c.execute("SELECT * FROM mensagens ORDER BY id").fetchall()]
    humanas: dict[str, list[dict]] = {}
    for m in ao_vivo:
        humanas.setdefault(m["protocolo"], []).append(m)
    conversas: dict[str, list[dict]] = {}
    for m in msgs:
        m["fontes"] = json.loads(m["fontes"] or "[]")
        conversas.setdefault(m["protocolo"] or f"sem-protocolo-{m['id']}", []).append(m)
    tickets_por_protocolo: dict[str, list[dict]] = {}
    for t in tks:
        if t["protocolo"]:
            tickets_por_protocolo.setdefault(t["protocolo"], []).append(t)

    saida = []
    for chave, ms in conversas.items():
        ultima = ms[-1]
        principal = max(ms, key=lambda m: ORDEM_URGENCIA.get(m["urgencia"], 0))  # a mensagem mais urgente
        tickets = tickets_por_protocolo.get(ultima["protocolo"] or "", [])
        abertos = [t for t in tickets if t["status"] != "resolvido"]
        ao_vivo_conv = humanas.get(ultima["protocolo"] or "", [])
        ultima_atividade = max([ultima["criado_em"]] + [m["criado_em"] for m in ao_vivo_conv])
        if any(t["status"] == "em_atendimento" for t in tickets):
            status = "em_atendimento_humano"
        elif abertos:
            status = ("encaminhado_comercial" if all(t["tipo"] == "oportunidade" for t in abertos)
                      else "transbordo_humano")
        elif tickets:
            status = "resolvido_humano"
        else:
            status = ultima["status"]
        saida.append({
            "protocolo": ultima["protocolo"],
            "cliente_nome": next((m["cliente_nome"] for m in reversed(ms) if m["cliente_nome"]), None),
            "cliente_telefone": next((m["cliente_telefone"] for m in reversed(ms) if m["cliente_telefone"]), None),
            "canal": ultima["canal"],
            "inicio": ms[0]["criado_em"],
            "ultima_atividade": ultima_atividade,
            "qtd_mensagens": len(ms) + sum(1 for m in ao_vivo_conv if m["autor"] == "cliente"),
            "ultima_mensagem": next((m["texto"] for m in reversed(ao_vivo_conv) if m["autor"] == "cliente"),
                                    ultima["mensagem"]),
            "mensagens_ao_vivo": ao_vivo_conv,
            "urgencia": principal["urgencia"],
            "categoria": principal["categoria"],
            "status": status,
            "setores": sorted({t["setor"] for t in tickets}),
            "tickets": tickets,
            "mensagens": ms,
        })
    saida.sort(key=lambda c: (c["ultima_atividade"], c["mensagens"][-1]["id"]), reverse=True)
    return saida[:limite]


def listar_tickets(status: str | None = None) -> list[dict]:
    sql = """SELECT t.*, a.cliente_nome, a.cliente_telefone, a.mensagem, a.categoria, a.sentimento
             FROM tickets t JOIN atendimentos a ON a.id = t.atendimento_id"""
    params: tuple = ()
    if status:
        sql += " WHERE t.status = ?"
        params = (status,)
    sql += """ ORDER BY CASE t.status WHEN 'em_atendimento' THEN 0 WHEN 'aberto' THEN 1 WHEN 'nao_resolvido' THEN 2
               ELSE 3 END,
               CASE t.prioridade WHEN 'critica' THEN 0 WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END, t.id DESC"""
    with _conn() as c:
        tickets = [dict(r) for r in c.execute(sql, params).fetchall()]
    for t in tickets:  # conversa ao vivo de cada chamado (para o atendente ver e responder)
        t["mensagens_ao_vivo"] = mensagens_da_conversa(t["protocolo"]) if t["protocolo"] else []
    return tickets


def atualizar_ticket(ticket_id: int, status: str, responsavel: str | None, resposta_humana: str | None) -> bool:
    with _conn() as c:
        cur = c.execute(
            """UPDATE tickets SET status=?, responsavel=COALESCE(?, responsavel),
               resposta_humana=COALESCE(?, resposta_humana), atualizado_em=? WHERE id=?""",
            (status, responsavel, resposta_humana, _now(), ticket_id),
        )
        if cur.rowcount and status == "resolvido":
            c.execute(
                """UPDATE atendimentos SET status='resolvido_humano',
                   resposta=COALESCE(?, resposta)
                   WHERE id=(SELECT atendimento_id FROM tickets WHERE id=?)""",
                (resposta_humana, ticket_id),
            )
        return cur.rowcount > 0


def metricas() -> dict:
    from collections import Counter
    conversas = listar_conversas(limite=100000)  # indicadores por conversa (protocolo), não por mensagem
    total = len(conversas)
    automaticos = sum(1 for c in conversas if not c["tickets"])  # resolvidas sem nenhum humano
    por_status = dict(Counter(c["status"] for c in conversas))
    por_categoria = dict(Counter(c["categoria"] for c in conversas))
    por_urgencia = dict(Counter(c["urgencia"] for c in conversas))
    with _conn() as c:
        q = lambda sql: c.execute(sql).fetchall()
        mensagens = q("SELECT COUNT(*) n FROM atendimentos")[0]["n"]
        por_motivo = {r["motivo"]: r["n"] for r in q("SELECT motivo, COUNT(*) n FROM tickets GROUP BY motivo")}
        por_setor = {r["setor"]: r["n"] for r in q("SELECT setor, COUNT(*) n FROM tickets GROUP BY setor")}
        oportunidades = q("SELECT COUNT(*) n FROM tickets WHERE tipo = 'oportunidade'")[0]["n"]
        tickets_abertos = q("SELECT COUNT(*) n FROM tickets WHERE status != 'resolvido'")[0]["n"]
        tempo_medio = q("SELECT AVG(tempo_ms) m FROM atendimentos")[0]["m"]
        por_dia = [dict(r) for r in q(
            """SELECT substr(criado_em,1,10) dia, COUNT(*) n FROM atendimentos
               GROUP BY dia ORDER BY dia DESC LIMIT 7""")][::-1]
    return {
        "total": total,
        "mensagens": mensagens,
        "automaticos": automaticos,
        "taxa_automacao": round(100 * automaticos / total, 1) if total else 0,
        "transbordos": sum(por_motivo.values()) - oportunidades,
        "oportunidades": oportunidades,
        "por_setor": por_setor,
        "tickets_abertos": tickets_abertos,
        "tempo_medio_ms": round(tempo_medio or 0),
        "por_status": por_status,
        "por_categoria": por_categoria,
        "por_urgencia": por_urgencia,
        "por_motivo": por_motivo,
        "por_dia": por_dia,
    }


def limpar_tudo():
    with _conn() as c:
        c.executescript("DELETE FROM tickets; DELETE FROM atendimentos; DELETE FROM conversas; "
                        "DELETE FROM mensagens; DELETE FROM sqlite_sequence;")
