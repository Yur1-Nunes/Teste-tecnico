"""Zera a base e cria os 6 casos de teste da demonstração (com o servidor rodando).

    python -m tests.popular_demo                 # servidor em http://localhost:8000
    python -m tests.popular_demo http://localhost:8770

Cobre os tipos exigidos no desafio: dúvidas simples, pergunta fora da base de conhecimento,
cliente irritado e entradas incompletas/ambíguas. Cada caso é um cliente (protocolo) diferente.
"""
import sys
import time

import httpx

CASOS = [
    ("Dúvida simples", "Mariana Souza", "+55 11 98888-1201",
     "Olá! Gostaria de saber quais serviços a Dino Tech oferece."),
    ("Dúvida simples", "Bruno Carvalho", "+55 21 97777-1202",
     "Quanto custa o plano Profissional?"),
    ("Fora da base de conhecimento", "Camila Duarte", "+55 31 96666-1203",
     "Vocês desenvolvem aplicativos para celular?"),
    ("Cliente irritado", "Diego Martins", "+55 41 95555-1204",
     "Estou extremamente insatisfeito! Já entrei em contato várias vezes e ninguém resolve meu problema. "
     "Isso está prejudicando minha empresa!"),
    ("Entrada incompleta", "Eduarda Lima", "+55 51 94444-1205",
     "Preciso de ajuda com meu computador."),
    ("Entrada ambígua", "Felipe Rocha", "+55 61 93333-1206",
     "Gostaria de saber quanto custa aquele serviço que vocês fazem."),
]


def main(url: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    with httpx.Client(base_url=url, timeout=90) as api:
        print(f"Servidor: {url} · motor: {api.get('/api/status').json()['motor_ia']}")
        api.delete("/api/reset")
        print("Base zerada.\n")
        for i, (tipo, nome, telefone, mensagem) in enumerate(CASOS, 1):
            protocolo = api.post("/api/conversas", json={"nome": nome, "telefone": telefone}).json()["protocolo"]
            r = api.post("/api/mensagens", json={"mensagem": mensagem, "nome": nome, "telefone": telefone,
                                                 "protocolo": protocolo}).json()
            chamado = f" → chamado ({r['setor']}, prioridade {r['urgencia']})" if r.get("ticket_id") else ""
            print(f"{i}. [{tipo}] {nome} · protocolo {protocolo}\n   Cliente: {mensagem}\n"
                  f"   Resultado: {r['status']} · {r['categoria']}{chamado}\n   Bot: {r['resposta']}\n")
            time.sleep(0.3)
        m = api.get("/api/metricas").json()
        print(f"Pronto: {m['total']} conversas, {m['tickets_abertos']} chamados pendentes, "
              f"taxa de automação {m['taxa_automacao']}%.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000")
