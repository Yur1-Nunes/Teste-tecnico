# Automação de Atendimento ao Cliente com IA

<p align="center"><img src="frontend/img/logo.png" width="120" alt="Dino Tech" /></p>

A **Dino Tech** presta **soluções de tecnologia, infraestrutura de TI e suporte técnico** para empresas. Este protótipo recebe mensagens de clientes vindas do **WhatsApp (simulado)**, classifica intenção e urgência, responde dúvidas usando **apenas** uma base de conhecimento interna e encaminha para um humano (com resumo estruturado) tudo que for sensível, não coberto ou de cliente insatisfeito. Todo atendimento fica registrado em **SQLite** e aparece num painel administrativo.

| Camada | Tecnologia |
|---|---|
| Páginas | HTML + CSS (sem framework) |
| Interação do chat e do painel | JavaScript puro |
| Lógica de automação | Python |
| API (frontend ↔ backend) | FastAPI |
| Inteligência artificial | Google Gemini (`gemini-3.5-flash-lite`) |
| Armazenamento | SQLite |

![Site com chat](docs/img/index.png)

---

## Como rodar (≈ 2 minutos)

```bash
git clone <url-do-repositorio>
cd <pasta>
python -m venv .venv && .venv\Scripts\activate      # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt

copy .env.example .env                              # Linux/Mac: cp .env.example .env
# edite .env e coloque sua GEMINI_API_KEY (grátis em https://aistudio.google.com/apikey)

uvicorn backend.main:app --reload
```

Abra **http://localhost:8000**.

> **Sem chave do Gemini o sistema continua funcionando** em modo *regras* (modo de reserva determinístico). Na apresentação isso é uma garantia: queda da API de IA não derruba o atendimento.

### As 4 telas

| Tela | URL | O que mostra |
|---|---|---|
| 1. Site + chat | `/index.html` (`#chat` abre o chat direto) | Página da empresa com o balão do WhatsApp. O chat tem botões com os casos de teste e um 👁 que mostra os "bastidores" (cada etapa marcada como **IA** ou **REGRA**). |
| 2. Painel | `/dashboard.html` | Total, taxa de automação, transbordos, chamados pendentes, tempo médio e gráficos por categoria, urgência, situação e motivo. |
| 3. Fila de chamados | `/tickets.html` | Casos que a IA **não** respondeu, ordenados por prioridade, com resumo estruturado. O atendente assume, responde e resolve. |
| 4. Histórico | `/historico.html` | Todos os atendimentos com busca, filtros, detalhe e exportação CSV. |
| FAQ público | `/faq.html` | As perguntas frequentes por categoria, com busca. É a mesma base que a IA consulta. |

| Painel | Fila de chamados |
|---|---|
| ![Painel](docs/img/dashboard.png) | ![Fila de chamados](docs/img/tickets.png) |

### Casos de teste

```bash
python -m tests.test_casos      # ou: pytest
```

Roda os 13 cenários abaixo contra a API (com banco temporário, sem sujar a demo) e confere o resultado esperado.

| # | Cenário | Mensagem | Resultado esperado |
|---|---|---|---|
| 1 | Dúvida simples | "Quanto custa o plano Profissional? Tem desconto no anual?" | Respondido pela IA (fonte PRC-01) |
| 2 | Suporte coberto | "Esqueci minha senha e não consigo acessar minha conta" | Respondido pela IA (fonte SUP-01) |
| 3 | **Fora da base** | "Vocês têm aplicativo para iPhone?" | Chamado para humano: *sem cobertura* |
| 4 | **Cliente irritado** | "ABSURDO! … Péssimo serviço!!!" | Chamado, urgência alta: *insatisfação* |
| 5 | Cancelamento/reembolso | "Quero cancelar minha assinatura e pedir reembolso" | Chamado, urgência crítica: *regra fixa* |
| 6 | **Ambígua** | "oi, não funciona" | Pede esclarecimento, sem chamado |
| 7 | Fora de escopo | "Qual a previsão do tempo pra amanhã?" | Resposta padrão de escopo |
| 8 | Risco jurídico | "Vou abrir reclamação no Procon…" | Chamado, urgência crítica |
| 9 | **Entrada vazia** | `"   "` | Pede esclarecimento |
| 10 | FAQ infraestrutura | "Vocês fazem migração para a nuvem AWS?" | Respondido pela IA (fonte SRV-02) |
| 11 | FAQ prazos | "Qual o prazo de atendimento de um chamado?" | Respondido pela IA (fonte PRZ-02) |
| 12 | FAQ contratos | "Qual a fidelidade do contrato?" | Respondido pela IA (fonte CAN-01) |
| 13 | FAQ preços | "Vocês fazem atendimento avulso, sem contrato?" | Respondido pela IA (fonte PRC-03) |

Os mesmos casos estão como botões dentro do chat, para a demonstração ao vivo.

---

## FAQ (base de conhecimento)

O FAQ fica em [`backend/knowledge_base.json`](backend/knowledge_base.json) e é **a única fonte** que a IA usa para responder. Cada pergunta tem um ID (citado nas respostas), a seção, as palavras-chave usadas na busca e a resposta oficial.

| Seção | Perguntas | Exemplos |
|---|---|---|
| 1. Informações institucionais | INS-01 a 03 | Quem é a Dino Tech, regiões atendidas, LGPD |
| 2. Produtos e serviços | SRV-01 a 04 | Soluções de tecnologia, infraestrutura de TI, suporte gerenciado |
| 3. Preços e orçamentos | PRC-01 a 03 | Planos por usuário, orçamento de projetos, hora técnica avulsa |
| 4. Contratação e planos | CTR-01 a 03 | Como contratar, mudar de plano, diagnóstico gratuito |
| 5. Pagamentos e faturamento | PAG-01 a 03 | Formas de pagamento, NFS-e, atraso |
| 6. Prazos e implantação | PRZ-01 a 03 | Início do suporte, SLA de chamados, duração de projetos |
| 7. Cancelamentos e contratos | CAN-01 a 04 | Vigência, cancelamento, reembolso, fim de contrato |
| 8. Atendimento comercial e negociação | COM-01 a 03 | Falar com consultor, descontos, indicação |
| Suporte técnico | SUP-01 a 05 | Senha, abrir chamado, lentidão, VPN, restaurar arquivo |

> Perguntas de **cancelamento e reembolso** estão no FAQ, mas a IA **nunca** responde a elas sozinha: a regra fixa abre um chamado e o texto do FAQ aparece para o atendente como apoio.
> As mensagens de transbordo prometem os mesmos prazos do SLA publicado (PRZ-02), para o bot não contradizer a política da empresa.

Para incluir uma pergunta, adicione um item ao JSON e reinicie o servidor. Rode os testes para conferir que a nova pergunta é encontrada.

---

## Arquitetura

```mermaid
flowchart LR
    WA[Cliente<br/>WhatsApp simulado] -->|POST /api/mensagens<br/>ou /webhook/whatsapp| API[FastAPI]
    API --> V[1. Validação<br/>REGRA]
    V --> C[2. Classificação<br/>IA Gemini → reserva por REGRA]
    C --> R{3. Regras de transbordo<br/>REGRA}
    R -->|cancelamento, reembolso,<br/>Procon, insatisfação| T[Chamado p/ humano<br/>+ resumo estruturado]
    R -->|ambígua| ESC[Pede esclarecimento]
    R -->|fora de escopo| FE[Resposta padrão]
    R -->|segue| KB[4. Busca na base<br/>REGRA]
    KB -->|nada encontrado| T
    KB --> G[5. Redação da resposta<br/>IA restrita aos artigos]
    G -->|coberto + fonte válida| OK[Resposta automática]
    G -->|não coberto| T
    T & ESC & FE & OK --> DB[(6. SQLite)]
    DB --> P[Painel · Chamados · Histórico]
```

```
backend/
  main.py              API FastAPI + serve o frontend
  automation.py        fluxo de atendimento (o coração do projeto)
  llm.py               cliente Gemini (saída JSON, temperatura 0.1, modo de reserva)
  database.py          SQLite: tabelas atendimentos e tickets (chamados), métricas
  knowledge_base.json  FAQ / base de conhecimento (31 perguntas em 9 seções)
frontend/
  index.html  faq.html  dashboard.html  tickets.html  historico.html
  css/style.css  js/chat.js  js/admin.js
tests/test_casos.py    casos de teste automatizados
```

### Onde há IA e onde há regra fixa

| Etapa | Quem decide | Por quê |
|---|---|---|
| Validação da entrada | Regra | Vazio/ilegível não precisa de IA. |
| Classificação (categoria, urgência, sentimento, resumo) | **IA** | Linguagem natural varia muito; regras não generalizam. Se a IA falhar ou devolver valor fora da lista, usa classificador por palavras-chave. |
| Transbordo (cancelamento, reembolso, jurídico, insatisfação) | **Regra** | Decisão de risco precisa ser previsível e auditável. Roda **sempre**, mesmo se a IA classificar diferente: a IA não consegue "desligar" um transbordo. |
| Busca na base de conhecimento | Regra | Busca determinística por palavras-chave: dá para explicar exatamente por que um artigo foi escolhido. |
| Redação da resposta | **IA** | Transforma o artigo em resposta natural e personalizada. |
| Mensagem ao cliente em transbordo/escopo/ambígua | Regra | Textos fixos com SLA por prioridade: nunca prometemos algo que a IA inventou. |
| Registro e chamado | Regra | — |

### Como evitamos alucinações

1. **Contexto fechado (busca + geração restrita):** o Gemini recebe só os 1–2 artigos recuperados, nunca a base inteira nem conhecimento livre. As instruções enviadas ao modelo proíbem inventar preços, prazos, endereços e procedimentos.
2. **Saída estruturada:** `response_mime_type=application/json` com `{coberto, resposta, fontes}` e `temperature=0.1`.
3. **"Não sei" é uma resposta válida:** se a IA indica `coberto: false`, não respondemos; abrimos um chamado.
4. **Validação de citação:** a resposta precisa citar ao menos um ID de artigo que foi realmente enviado. Citação ausente ou inventada → tratada como não coberta → humano.
5. **Valores fora da lista são rejeitados:** categoria/urgência que não pertençam ao conjunto permitido derrubam para o classificador de regras.
6. **Regras de risco fora da IA:** cancelamento, reembolso, Procon e insatisfação nunca dependem do modelo.
7. **Resposta literal de reserva:** sem IA, a resposta é o texto do artigo da base, sem nenhuma geração.

### Registro estruturado (SQLite, `data/atendimentos.db`)

- **atendimentos:** cliente (nome, telefone), canal, mensagem, categoria, urgência, sentimento, resposta enviada, situação (`respondido_ia`, `transbordo_humano`, `resolvido_humano`, `aguardando_cliente`, `fora_escopo`), motivo do transbordo, fontes citadas, motor (gemini/regras), tempo de processamento.
- **tickets (chamados):** prioridade, motivo, resumo estruturado, trecho da base relacionado (apoio ao atendente), situação (`aberto` → `em_atendimento` → `resolvido`), responsável e resposta humana.

### API

| Método | Rota | Descrição |
|---|---|---|
| POST | `/api/mensagens` | `{mensagem, nome, telefone, canal}` → processa e devolve resposta + registro das etapas |
| POST | `/webhook/whatsapp` | Mesmo fluxo, aceitando o formato de mensagem da WhatsApp Cloud API (Meta) |
| GET | `/api/faq` | FAQ agrupado por seção |
| GET | `/api/atendimentos` | Histórico |
| GET | `/api/tickets?status=` | Fila de chamados |
| PATCH | `/api/tickets/{id}` | `{status, responsavel, resposta_humana}` |
| GET | `/api/metricas` | Indicadores do painel |
| DELETE | `/api/reset` | Limpa a base (para a demo) |
| GET | `/docs` | Documentação interativa da API, gerada pelo FastAPI |

---

## Próximos passos (fora do escopo do protótipo)

- Conectar ao WhatsApp real (a rota `/webhook/whatsapp` já aceita o formato da Meta) e enviar a resposta do atendente de volta ao cliente.
- Trocar a busca por palavras-chave por busca semântica (vetores) quando a base crescer.
- Memória de conversa por telefone (hoje cada mensagem é tratada isoladamente).
- Autenticação no painel administrativo.
