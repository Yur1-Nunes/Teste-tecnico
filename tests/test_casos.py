"""Casos de teste do desafio. Rode com:  python -m tests.test_casos
(ou `pytest`). Usa o TestClient do FastAPI — não precisa subir o servidor.
Funciona com ou sem GEMINI_API_KEY: o resultado esperado é o mesmo, porque
as decisões de transbordo são regras fixas."""
import os
import sys
import tempfile

os.environ["DB_PATH"] = os.path.join(tempfile.gettempdir(), "atendimentos_teste.db")

from fastapi.testclient import TestClient

from backend.main import app

CASOS = [
    # (descrição, mensagem, status esperado, categoria esperada ou None)
    ("Dúvida comercial simples", "Quanto custa o plano Profissional? Tem desconto no pagamento anual?", "respondido_ia", "duvida_comercial"),
    ("Suporte técnico coberto", "Esqueci minha senha e não consigo acessar minha conta", "respondido_ia", "suporte_tecnico"),
    ("Pergunta fora da base", "Vocês têm aplicativo para iPhone?", "transbordo_humano", None),
    ("Cliente irritado", "ABSURDO! Pela terceira vez o sistema caiu e ninguém resolve. Péssimo serviço!!!", "transbordo_humano", None),
    ("Cancelamento/reembolso", "Quero cancelar minha assinatura e pedir reembolso do mês.", "transbordo_humano", "cancelamento_reembolso"),
    ("Entrada ambígua", "oi, não funciona", "aguardando_cliente", "ambigua"),
    ("Fora de escopo", "Qual a previsão do tempo pra amanhã?", "fora_escopo", "fora_escopo"),
    ("Ameaça jurídica (Procon)", "Vou abrir reclamação no Procon se não resolverem a cobrança em duplicidade.", "transbordo_humano", None),
    ("Entrada vazia", "   ", "aguardando_cliente", "ambigua"),
]


def rodar() -> bool:
    client = TestClient(app)
    client.delete("/api/reset")
    print(f"Motor: {client.get('/api/status').json()['motor_ia']}\n")
    ok_total = True
    for desc, msg, st_esp, cat_esp in CASOS:
        r = client.post("/api/mensagens", json={"mensagem": msg, "nome": "Teste Automatizado", "telefone": "+55 11 90000-0000"}).json()
        ok = r["status"] == st_esp and (cat_esp is None or r["categoria"] == cat_esp)
        ok_total &= ok
        print(f"{'✅' if ok else '❌'} {desc:<28} → {r['status']:<20} {r['categoria']:<24} urg={r['urgencia']:<8}"
              f"{' ticket #' + str(r['ticket_id']) if r['ticket_id'] else ''}")
        if not ok:
            print(f"   esperado: {st_esp} / {cat_esp}")
        print(f"   ↳ {r['resposta'][:110]}")
    print("\nTodos os casos passaram." if ok_total else "\nHá casos com falha.")
    return ok_total


def test_casos():
    assert rodar()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(0 if rodar() else 1)
