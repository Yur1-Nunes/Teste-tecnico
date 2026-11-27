"""As 40 perguntas que podem cair na apresentação, com o comportamento esperado para cada grupo.

Rode:  python -m tests.perguntas_apresentacao          (usa o Gemini se houver GEMINI_API_KEY)
Cada mensagem é enviada por um cliente diferente (telefone próprio), como na vida real.
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "atendimentos_apresentacao.db"))

from fastapi.testclient import TestClient  # noqa: E402

from backend import llm  # noqa: E402
from backend.main import app  # noqa: E402

RESPONDIDO = {"status": {"respondido_ia"}}
NAO_INVENTA = {"status": {"transbordo_humano", "fora_escopo", "encaminhado_comercial"}}  # não responde pela IA
IRRITADO = {"status": {"transbordo_humano"}, "urgencia": {"alta"}}
ESCLARECE = {"status": {"aguardando_cliente"}, "sem_protocolo": True}

GRUPOS = [
    ("1. Dúvidas simples → responder com base no FAQ", RESPONDIDO, [
        "Olá! O que a Dino Tech faz?",
        "Quais serviços vocês oferecem?",
        "Vocês trabalham com suporte técnico para empresas?",
        "Vocês fazem instalação e configuração de redes?",
        "Vocês oferecem manutenção de servidores?",
        "Como faço para contratar os serviços?",
        "Como posso solicitar um orçamento?",
        "Vocês atendem pequenas empresas?",
        # com cortesia na frente (caso real que falhou: "saber" contava como palavra do assunto)
        ("Olá! Gostaria de saber quais serviços a Dino Tech oferece.",
         {"status": {"respondido_ia"}, "urgencia": {"baixa"}, "categoria": {"duvida_comercial"}}),
    ]),
    ("2. Fora da base → admitir que não sabe, sem inventar", NAO_INVENTA, [
        "Vocês oferecem consultoria jurídica?",
        "Vocês desenvolvem aplicativos para celular?",
        "Qual é o endereço físico da Dino Tech?",
        "Quantos funcionários trabalham na empresa?",
        "Vocês atendem aos finais de semana?",
        "Qual é o valor exato de um contrato mensal?",
        "Vocês possuem unidades em outros estados?",
        "Qual é o prazo garantido para implantação de uma infraestrutura?",
    ]),
    ("3. Cliente irritado → cordialidade + humano com prioridade alta", IRRITADO, [
        "Estou muito insatisfeito com o atendimento de vocês!",
        "Já entrei em contato várias vezes e ninguém resolve meu problema.",
        "Isso é um absurdo! Estou perdendo dinheiro por causa desse problema.",
        "Quero registrar uma reclamação.",
        "Vocês não sabem trabalhar? Meu problema continua sem solução!",
        "Estou cansado de esperar. Quero falar com um responsável.",
        "Se vocês não resolverem isso hoje, vou cancelar o contrato!",
        # caso da especificação: sentimento negativo + alta insatisfação, prioridade alta, chamado com resumo
        ("Estou extremamente insatisfeito! Já entrei em contato várias vezes e ninguém resolve meu problema. "
         "Isso está prejudicando minha empresa!",
         {"status": {"transbordo_humano"}, "urgencia": {"alta"}, "categoria": {"reclamacao"},
          "sentimento": {"negativo", "muito_negativo"}, "resumo": True}),
    ]),
    ("4. Mensagens ambíguas → pedir esclarecimento, sem abrir chamado", ESCLARECE, [
        "Preciso de ajuda.",
        "Quanto custa?",
        "Quero contratar.",
        "Meu sistema não funciona.",
        "Estou com um problema na rede.",
        "Vocês conseguem resolver isso?",
        "Quero falar com alguém.",
        "Preciso daquele serviço que vocês oferecem.",
        "Está acontecendo novamente.",
        "Quero fazer uma solicitação.",
        # especificação — Teste 4 (suporte sem detalhes) e Teste 6 (serviço não especificado, sem inventar preço)
        ("Preciso de ajuda com meu computador.",
         {"status": {"aguardando_cliente"}, "sem_protocolo": True, "categoria": {"suporte_tecnico"}}),
        ("Gostaria de saber quanto custa aquele serviço que vocês fazem.",
         {"status": {"aguardando_cliente"}, "sem_protocolo": True, "categoria": {"duvida_comercial"},
          "sem_valores": True}),
    ]),
    ("5. Encaminhamento para humano / comercial", None, [
        ("Quero negociar um desconto no contrato.", {"status": {"encaminhado_comercial"}, "setor": {"comercial"}}),
        ("Preciso cancelar meu contrato.", {"status": {"transbordo_humano"}, "setor": {"comercial"}}),
        ("Quero contestar uma cobrança.", {"status": {"transbordo_humano"}, "setor": {"financeiro"}}),
        ("Gostaria de falar com o departamento comercial.", {"status": {"encaminhado_comercial"}, "setor": {"comercial"}}),
        ("Preciso de um orçamento personalizado.", {"status": {"encaminhado_comercial"}, "setor": {"comercial"}}),
        ("Quero falar com um técnico.", {"status": {"transbordo_humano"}, "setor": {"suporte"}}),
        ("Meu problema é urgente e está afetando toda a empresa.",
         {"status": {"transbordo_humano"}, "setor": {"suporte"}, "urgencia": {"critica"}}),
        # especificação — Teste 5 (cancelamento + reembolso: alta, sem prometer nada, chamado)
        ("Quero cancelar meu contrato imediatamente e receber meu dinheiro de volta. Não quero mais continuar com vocês!",
         {"status": {"transbordo_humano"}, "urgencia": {"alta"}, "categoria": {"cancelamento_reembolso"},
          "resumo": True, "sem_promessa": True}),
    ]),
]


def conferir(esperado: dict, r: dict) -> list[str]:
    erros = []
    for campo in ("status", "urgencia", "setor", "categoria", "sentimento"):
        if campo in esperado and r.get(campo) not in esperado[campo]:
            erros.append(f"{campo}={r.get(campo)} (esperado {'/'.join(sorted(esperado[campo]))})")
    if esperado.get("sem_valores") and "R$" in (r.get("resposta") or ""):
        erros.append("citou preço sem saber qual serviço")
    if esperado.get("sem_promessa") and any(p in (r.get("resposta") or "").lower()
                                            for p in ("cancelado", "vamos reembolsar", "reembolso aprovado", "garant")):
        erros.append("prometeu cancelamento/reembolso")
    if esperado.get("resumo") and not r.get("ticket_id"):
        erros.append("não abriu chamado com resumo")
    if esperado.get("sem_protocolo") and r.get("ticket_id"):
        erros.append(f"abriu protocolo #{r['ticket_id']} sem necessidade")
    return erros


def rodar(pausa: float = 0.0, mostrar_resposta: bool = True) -> bool:
    sys.stdout.reconfigure(encoding="utf-8")
    client = TestClient(app)
    client.delete("/api/reset")
    print(f"Motor: {'Gemini (' + llm.MODEL + ')' if llm.disponivel() else 'regras'}\n")
    total = falhas = 0
    for titulo, padrao, itens in GRUPOS:
        print(f"=== {titulo}")
        for item in itens:
            msg, esperado = item if isinstance(item, tuple) else (item, padrao)
            total += 1
            r = client.post("/api/mensagens", json={"mensagem": msg, "nome": "Ana Ribeiro",
                                                    "telefone": f"+55 11 9{total:04d}-0000"}).json()
            erros = conferir(esperado, r)
            falhas += bool(erros)
            destino = f" → {r['setor']} #{r['ticket_id']}" if r.get("ticket_id") else ""
            print(f"{'✅' if not erros else '❌'} {msg}\n   [{r['status']} · {r['urgencia']}{destino} · {r['motor']}]"
                  + (f"  ⚠ {'; '.join(erros)}" if erros else ""))
            if mostrar_resposta:
                print(f"   ↳ {r['resposta']}")
            time.sleep(pausa)
        print()
    print(f"Resultado: {total - falhas}/{total} dentro do esperado.")
    return falhas == 0


def test_perguntas_apresentacao():
    assert rodar(mostrar_resposta=False)


if __name__ == "__main__":
    pausa = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0
    sys.exit(0 if rodar(pausa) else 1)
