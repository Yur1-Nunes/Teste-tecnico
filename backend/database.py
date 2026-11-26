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
            """
        )
        # migração de bancos criados antes das colunas setor/tipo
        colunas = {r["name"] for r in c.execute("PRAGMA table_info(tickets)")}
        if "setor" not in colunas:
            c.execute("ALTER TABLE tickets ADD COLUMN setor TEXT NOT NULL DEFAULT 'atendimento'")
        if "tipo" not in colunas:
            c.execute("ALTER TABLE tickets ADD COLUMN tipo TEXT NOT NULL DEFAULT 'chamado'")


def _now():
    return datetime.now().isoformat(timespec="seconds")


def salvar_atendimento(d: dict) -> int:
    with _conn() as c:
        cur = c.execute(
            """INSERT INTO atendimentos (criado_em, canal, cliente_nome, cliente_telefone, mensagem,
               categoria, urgencia, sentimento, resposta, status, motivo_transbordo, fontes, motor, tempo_ms)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                _now(), d["canal"], d.get("cliente_nome"), d.get("cliente_telefone"), d["mensagem"],
                d["categoria"], d["urgencia"], d.get("sentimento"), d.get("resposta"), d["status"],
                d.get("motivo_transbordo"), json.dumps(d.get("fontes", [])), d.get("motor"), d.get("tempo_ms"),
            ),
        )
        return cur.lastrowid


def criar_ticket(atendimento_id: int, prioridade: str, motivo: str, resumo: str, resposta_sugerida: str | None,
                 setor: str = "atendimento", tipo: str = "chamado") -> int:
    """tipo: 'chamado' (atendimento humano) ou 'oportunidade' (lead para o comercial)."""
    with _conn() as c:
        cur = c.execute(
            """INSERT INTO tickets (atendimento_id, criado_em, atualizado_em, prioridade, motivo, resumo,
               resposta_sugerida, setor, tipo) VALUES (?,?,?,?,?,?,?,?,?)""",
            (atendimento_id, _now(), _now(), prioridade, motivo, resumo, resposta_sugerida, setor, tipo),
        )
        return cur.lastrowid


def atualizar_resposta(atendimento_id: int, resposta: str):
    with _conn() as c:
        c.execute("UPDATE atendimentos SET resposta=? WHERE id=?", (resposta, atendimento_id))


def _desde(minutos: int) -> str:
    return (datetime.now() - timedelta(minutes=minutos)).isoformat(timespec="seconds")


def historico_cliente(telefone: str | None, minutos: int = 60, limite: int = 4) -> list[dict]:
    """Últimas trocas do mesmo cliente (memória da conversa), da mais antiga para a mais recente."""
    if not telefone:
        return []
    with _conn() as c:
        rows = c.execute(
            """SELECT mensagem, resposta FROM atendimentos WHERE cliente_telefone=? AND criado_em >= ?
               ORDER BY id DESC LIMIT ?""", (telefone, _desde(minutos), limite)).fetchall()
    return [dict(r) for r in rows][::-1]


def chamado_aberto_do_cliente(telefone: str | None, minutos: int = 240) -> dict | None:
    """Chamado/oportunidade ainda não resolvido do mesmo cliente, aberto nas últimas horas."""
    if not telefone:
        return None
    with _conn() as c:
        r = c.execute(
            """SELECT t.* FROM tickets t JOIN atendimentos a ON a.id = t.atendimento_id
               WHERE a.cliente_telefone = ? AND t.status != 'resolvido' AND t.criado_em >= ?
               ORDER BY t.id DESC LIMIT 1""", (telefone, _desde(minutos))).fetchone()
    return dict(r) if r else None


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


def listar_tickets(status: str | None = None) -> list[dict]:
    sql = """SELECT t.*, a.cliente_nome, a.cliente_telefone, a.mensagem, a.categoria, a.sentimento
             FROM tickets t JOIN atendimentos a ON a.id = t.atendimento_id"""
    params: tuple = ()
    if status:
        sql += " WHERE t.status = ?"
        params = (status,)
    sql += """ ORDER BY CASE t.status WHEN 'aberto' THEN 0 WHEN 'em_atendimento' THEN 1 ELSE 2 END,
               CASE t.prioridade WHEN 'critica' THEN 0 WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END, t.id DESC"""
    with _conn() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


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
    with _conn() as c:
        q = lambda sql: c.execute(sql).fetchall()
        total = q("SELECT COUNT(*) n FROM atendimentos")[0]["n"]
        por_status = {r["status"]: r["n"] for r in q("SELECT status, COUNT(*) n FROM atendimentos GROUP BY status")}
        por_categoria = {r["categoria"]: r["n"] for r in q("SELECT categoria, COUNT(*) n FROM atendimentos GROUP BY categoria")}
        por_urgencia = {r["urgencia"]: r["n"] for r in q("SELECT urgencia, COUNT(*) n FROM atendimentos GROUP BY urgencia")}
        por_motivo = {r["motivo"]: r["n"] for r in q("SELECT motivo, COUNT(*) n FROM tickets GROUP BY motivo")}
        por_setor = {r["setor"]: r["n"] for r in q("SELECT setor, COUNT(*) n FROM tickets GROUP BY setor")}
        oportunidades = q("SELECT COUNT(*) n FROM tickets WHERE tipo = 'oportunidade'")[0]["n"]
        tickets_abertos = q("SELECT COUNT(*) n FROM tickets WHERE status != 'resolvido'")[0]["n"]
        tempo_medio = q("SELECT AVG(tempo_ms) m FROM atendimentos")[0]["m"]
        por_dia = [dict(r) for r in q(
            """SELECT substr(criado_em,1,10) dia, COUNT(*) n FROM atendimentos
               GROUP BY dia ORDER BY dia DESC LIMIT 7""")][::-1]
    automaticos = por_status.get("respondido_ia", 0) + por_status.get("fora_escopo", 0)
    return {
        "total": total,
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
        c.executescript("DELETE FROM tickets; DELETE FROM atendimentos; DELETE FROM sqlite_sequence;")
