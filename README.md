# Dino Tech · Automação de Atendimento ao Cliente com IA

<p align="center"><img src="frontend/img/logo.png" width="120" alt="Dino Tech" /></p>

Protótipo funcional de atendimento automatizado para a **Dino Tech**, empresa fictícia de **soluções de tecnologia, infraestrutura de TI e suporte técnico** para empresas.

O cliente escreve pelo **WhatsApp (simulado no site)**. O sistema:

1. **classifica** a mensagem (intenção, urgência e sentimento);
2. **consulta o FAQ** da empresa e responde **só com o que está escrito nele**;
3. **não responde sozinho** quando o assunto é sensível (cancelamento, reembolso, cobrança, contrato, Procon), quando o FAQ não cobre a pergunta ou quando o cliente está insatisfeito. Nesses casos abre um **chamado com resumo estruturado** para um atendente;
4. **registra tudo** no banco (cliente, categoria, urgência, resposta, situação) e mostra num **painel administrativo**, onde o atendente pode **assumir a conversa e falar com o cliente ao vivo**.

![Site com chat](docs/img/index.png)

---

## Sumário

1. [Situação da entrega](#1-situação-da-entrega)
2. [Tecnologias e conexões](#2-tecnologias-e-conexões)
3. [Como rodar](#3-como-rodar)
4. [As telas](#4-as-telas)
5. [Arquitetura e fluxo de uma mensagem](#5-arquitetura-e-fluxo-de-uma-mensagem)
6. [Onde há IA e onde há regra fixa](#6-onde-há-ia-e-onde-há-regra-fixa)
7. [Regras que mantêm a IA no contexto (anti-alucinação)](#7-regras-que-mantêm-a-ia-no-contexto-anti-alucinação)
8. [Regras de encaminhamento (human-in-the-loop)](#8-regras-de-encaminhamento-human-in-the-loop)
9. [Conversa: protocolo, memória e triagem](#9-conversa-protocolo-memória-e-triagem)
10. [Atendimento humano ao vivo](#10-atendimento-humano-ao-vivo)
11. [Base de conhecimento (FAQ)](#11-base-de-conhecimento-faq)
12. [Banco de dados](#12-banco-de-dados)
13. [API](#13-api)
14. [Estrutura do código](#14-estrutura-do-código)
15. [Testes e casos de demonstração](#15-testes-e-casos-de-demonstração)
16. [Limitações e próximos passos](#16-limitações-e-próximos-passos)

---

## 1. Situação da entrega

| Requisito do desafio | Situação | Onde está |
|---|---|---|
| Receber mensagem simulada de WhatsApp | ✅ Pronto | Chat do site + rota `/webhook/whatsapp` no formato da Meta |
| Classificar intenção e urgência | ✅ Pronto | `classificar()` em [backend/automation.py](backend/automation.py) |
| Consultar base de conhecimento para responder | ✅ Pronto | `buscar_base()` + `redigir_resposta()` e [backend/knowledge_base.json](backend/knowledge_base.json) |
| Transbordo para humano (sem cobertura, cancelamento/reembolso, insatisfação) | ✅ Pronto | `regra_de_encaminhamento()` + fila de chamados |
| Resumo estruturado no chamado | ✅ Pronto | Campo `resumo` da tabela `tickets` |
| Registro estruturado (cliente, categoria, urgência, resposta, status) | ✅ Pronto | SQLite, tabela `atendimentos` |
| Pelo menos 6 casos de teste | ✅ 62 verificações automáticas + 45 perguntas da apresentação, todas passando | [tests/](tests/) |
| Documentação (arquitetura, IA x regra, anti-alucinação) | ✅ Este README | — |

**Testado em:** Windows 11, Python 3.12, FastAPI 0.165, Uvicorn 0.54, google-genai 3.6.

**Resultado atual dos testes:**

```
python -m tests.test_casos              → Todos os casos passaram (62 verificações)
python -m tests.perguntas_apresentacao  → 45/45 dentro do esperado
```

O sistema funciona **com ou sem IA**. Sem a chave do Gemini, sem internet, acima do limite gratuito ou com `IA_ATIVA=false`, ele continua atendendo em **modo regras** (respostas literais do FAQ e regras determinísticas). Uma queda da API de IA não derruba o atendimento.

---

## 2. Tecnologias e conexões

### Tecnologias

| Camada | Tecnologia | Uso |
|---|---|---|
| Páginas | HTML5 + CSS3 (sem framework) | Site, chat, painel, fila, histórico, FAQ |
| Interação | JavaScript puro (`fetch`) | Chat e painel conversam com a API |
| Backend | Python 3.12 | Toda a lógica de atendimento |
| API | FastAPI + Uvicorn | Rotas REST e entrega das páginas |
| Validação de dados | Pydantic (vem com o FastAPI) | Formato das requisições |
| IA | Google Gemini (`gemini-3.5-flash-lite`) pelo SDK `google-genai` | Classificar e redigir respostas |
| Banco | SQLite (módulo `sqlite3` do Python) | Registro de conversas, mensagens e chamados |
| Configuração | `python-dotenv` | Lê a chave e as opções do arquivo `.env` |
| Testes | `TestClient` do FastAPI (`httpx`) | Testes automáticos contra a API |

Dependências em [requirements.txt](requirements.txt): `fastapi`, `uvicorn[standard]`, `google-genai`, `python-dotenv`, `httpx`.

### Conexões

```mermaid
flowchart LR
    N[Navegador<br/>chat e painel] -- "HTTP/JSON (REST)<br/>fetch, mesma origem" --> F[FastAPI<br/>Uvicorn]
    N -- "consulta a cada 3 s<br/>(polling)" --> F
    W[WhatsApp Cloud API<br/>Meta] -. "webhook HTTP POST<br/>(pronto, não conectado)" .-> F
    F -- "HTTPS + chave de API<br/>SDK google-genai" --> G[Google Gemini]
    F -- "arquivo local<br/>sqlite3" --> D[(SQLite<br/>data/atendimentos.db)]
    F -- "leitura na inicialização" --> K[knowledge_base.json<br/>FAQ]
```

| Conexão | Tipo | Detalhes |
|---|---|---|
| Navegador → servidor | HTTP REST com JSON | O mesmo servidor entrega as páginas e a API (mesma origem, sem CORS). Páginas vão com `Cache-Control: no-cache` para nunca mostrar versão antiga. |
| Conversa ao vivo (cliente ↔ atendente) | Polling HTTP a cada 3 s | O chat consulta `GET /api/conversas/{protocolo}/mensagens?depois=<último id>` e recebe só as mensagens novas. A fila de chamados e o painel também se atualizam a cada 3 s. Escolhido no lugar de WebSocket por ser mais simples e suficiente para o protótipo. |
| Servidor → Gemini | HTTPS pelo SDK oficial `google-genai` | Chave `GEMINI_API_KEY` no `.env` (nunca vai para o navegador nem para o GitHub). Saída em JSON, temperatura 0,1. Até 3 tentativas em erro temporário (503/429); depois cai para o modo regras. |
| Servidor → banco | Arquivo local SQLite | `data/atendimentos.db`, criado sozinho na primeira execução. Sem servidor de banco. |
| WhatsApp real → servidor | Webhook HTTP POST | `POST /webhook/whatsapp` já aceita o formato da WhatsApp Cloud API (Meta). Falta só configurar o número e enviar a resposta de volta. |

### Variáveis de ambiente (`.env`)

| Variável | Exemplo | O que faz |
|---|---|---|
| `GEMINI_API_KEY` | `AIza...` | Chave do Gemini (grátis em https://aistudio.google.com/apikey). Sem ela, modo regras. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Modelo usado. |
| `IA_ATIVA` | `true` / `false` | Liga ou desliga a IA sem apagar a chave. Reinicie o servidor depois de mudar. |
| `DB_PATH` | (opcional) | Outro arquivo de banco. Os testes usam isso para não mexer na demonstração. |

O `.env` está no `.gitignore`. O repositório traz só o modelo [.env.example](.env.example).

---

## 3. Como rodar

```bash
git clone <url-do-repositorio>
cd <pasta>
python -m venv .venv
.venv\Scripts\activate                 # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt

copy .env.example .env                 # Linux/Mac: cp .env.example .env
# edite o .env e coloque sua GEMINI_API_KEY

uvicorn backend.main:app --reload
```

Abra **http://localhost:8000**. Se a porta estiver ocupada: `uvicorn backend.main:app --port 8770`.

Para ver qual motor está ativo: `GET /api/status` → `"Gemini (gemini-3.5-flash-lite)"`, `"Regras (IA desativada no .env)"` ou `"Regras (sem GEMINI_API_KEY)"`.

> **Limite gratuito do Gemini:** 15 requisições por minuto. Cada mensagem usa de 0 a 2 chamadas (saudações, menus e despedidas não usam IA). Se passar do limite, aquela mensagem é atendida em modo regras.

---

## 4. As telas

| Tela | Endereço | O que faz |
|---|---|---|
| 1. Site + chat | `/index.html` | Página da empresa com a mensagem "Estamos aqui pra te ajudar" e uma seta para o balão do WhatsApp. O chat abre com o **protocolo de 6 dígitos** já na primeira mensagem. O cliente preenche o próprio nome (e o telefone, se quiser). O botão ↻ começa uma conversa nova. |
| 2. Painel | `/dashboard.html` | Indicadores em tempo real: conversas, taxa de automação, transbordos, oportunidades, chamados pendentes, tempo médio. Gráficos por categoria, urgência, situação, motivo e setor. Clicar numa conversa abre a conversa completa ali mesmo. |
| 3. Fila de chamados | `/tickets.html` | Chamados e oportunidades ordenados por situação e prioridade, com o **resumo do caso** e o trecho do FAQ relacionado. O atendente **assume**, **conversa com o cliente ao vivo** e encerra como **Resolvido** ou **Não resolvido**. Filtros por situação e setor. |
| 4. Histórico | `/historico.html` | Uma linha por protocolo. Ao clicar, abre a conversa inteira (cliente, assistente e atendente, com horário) e os chamados dela. Busca, filtros e exportação CSV. |
| FAQ público | `/faq.html` | As 31 perguntas por seção, com busca. É a mesma base que o assistente consulta. |
| Documentação da API | `/docs` | Gerada automaticamente pelo FastAPI. |

Atalho para a apresentação: `/index.html#chat-trace` abre o chat mostrando, em cada resposta, as **etapas** do processamento marcadas como **IA** ou **REGRA**, além de categoria, urgência e tempo.

| Site | Chat com protocolo e resposta do FAQ |
|---|---|
| ![Site](docs/img/index.png) | ![Chat](docs/img/chat.png) |

| Painel | Fila de chamados |
|---|---|
| ![Painel](docs/img/dashboard.png) | ![Fila de chamados](docs/img/tickets.png) |

| Histórico | FAQ |
|---|---|
| ![Histórico](docs/img/historico.png) | ![FAQ](docs/img/faq.png) |

---

## 5. Arquitetura e fluxo de uma mensagem

```mermaid
flowchart TD
    A[Mensagem do cliente] --> P[0. Protocolo da conversa · REGRA]
    P --> M[1. Máscara de CPF/cartão · REGRA]
    M --> H{Atendente humano<br/>na conversa?}
    H -->|sim| HU[Mensagem vai para o atendente<br/>o assistente fica em silêncio]
    H -->|não| R{Atalhos · REGRA<br/>menu, despedida,<br/>saudação, vazia}
    R -->|sim| RR[Resposta pronta, sem IA]
    R -->|não| C[2. Classificação<br/>IA, com reserva por REGRA]
    C --> E{3. Regras de encaminhamento · REGRA}
    E -->|cancelamento, cobrança, contrato,<br/>Procon, insatisfação, urgência| T[Chamado para o setor<br/>+ resumo estruturado]
    E -->|negociação, orçamento,<br/>falar com vendedor| O[Oportunidade comercial]
    E -->|pediu atendente| TR[Triagem: pergunta o assunto antes]
    E -->|vaga| ESC[Pergunta de esclarecimento]
    E -->|fora do escopo| FE[Explica o que a Dino Tech faz]
    E -->|segue| KB[4. Busca no FAQ · REGRA]
    KB -->|nada encontrado| T
    KB --> G[5. Redação da resposta<br/>IA só com os artigos encontrados]
    G --> V{6. Validação · REGRA<br/>coberto? fonte? confiança?<br/>valores? dados sensíveis?}
    V -->|ok| OK[Resposta automática]
    V -->|falhou| T
    T & O & TR & ESC & FE & OK & RR & HU --> DB[(7. Registro no SQLite)]
    DB --> PN[Painel · Fila · Histórico]
```

Passo a passo (função `processar_mensagem` em [backend/automation.py](backend/automation.py)):

| # | Etapa | O que acontece |
|---|---|---|
| 0 | Protocolo | Cada conversa tem um protocolo de 6 dígitos. O chat recebe ao abrir (`POST /api/conversas`). Pelo webhook, reaproveita o protocolo do mesmo telefone das últimas 4 horas ou cria um novo. |
| 1 | Proteção de dados | CPF e número de cartão viram `***` **antes** de ir para a IA e para o banco. |
| — | Atendente na conversa | Se um atendente assumiu, a mensagem vai para ele e o assistente não responde. |
| — | Atalhos sem IA | Resposta a um menu numerado ("1", "2"...), despedida ("não, obrigado"), saudação ("oi") e mensagem vazia/ilegível têm respostas prontas. |
| 2 | Classificação | A IA devolve categoria, urgência, sentimento, encaminhamento sugerido, resumo e dados faltantes. Valor fora da lista permitida → classificador por palavras-chave. |
| 3 | Regras de encaminhamento | Termos fixos decidem se vai para humano ou comercial (detalhes na seção 8). Sempre prevalecem sobre a IA. |
| 4 | Busca no FAQ | Pontua os 31 artigos pelas palavras-chave e pega os 2 melhores. |
| 5 | Redação | A IA escreve a resposta usando **só** esses 2 artigos. Sem IA, usa o trecho literal do artigo. |
| 6 | Validação | Confere cobertura, fonte citada, confiança, valores e pedido de dados sensíveis. Qualquer falha → chamado. |
| 7 | Registro | Salva a mensagem, a resposta e, se houver, o chamado com resumo. O painel mostra na hora. |

---

## 6. Onde há IA e onde há regra fixa

| Etapa | Quem decide | Por quê |
|---|---|---|
| Protocolo, máscara de dados, saudação, menus, despedida | Regra | Não precisa de IA e não pode errar. |
| Classificação (categoria, urgência, sentimento, resumo) | **IA** (reserva por regra) | Linguagem natural varia muito. Se a IA falhar, palavras-chave assumem. |
| Encaminhamento para humano/comercial | **Regra** | Decisão de risco precisa ser previsível e auditável. A IA não consegue impedir um encaminhamento; ela só sugere quando nenhuma regra disparou. |
| Prioridade do chamado | Regra | Segue a política da empresa (tabela da seção 8), não a opinião do modelo. |
| Busca no FAQ | Regra | Determinística: dá para explicar por que um artigo foi escolhido. |
| Redação da resposta | **IA** | Transforma o artigo em resposta natural e responde só o que foi perguntado. |
| Acolhimento em encaminhamentos e perguntas de esclarecimento | **IA** (validada) | Deixa a conversa humana ("o que aconteceu?"). Se a IA escrever número, promessa ou pedir dado sensível, o texto é descartado e entra a mensagem pronta. |
| Fatos na mensagem (protocolo, "vou te transferir") | Regra | Sempre texto fixo: a IA nunca escreve protocolo, prazo ou valor. |
| Validação da resposta | Regra | A saída da IA é conferida antes de chegar ao cliente. |
| Registro e chamado | Regra | — |

---

## 7. Regras que mantêm a IA no contexto (anti-alucinação)

### 7.1 O que a IA recebe

- **Só os artigos encontrados (no máximo 2)**, nunca o FAQ inteiro nem conhecimento livre.
- As **últimas 4 trocas da conversa**, marcadas como contexto. A IA deve responder só a mensagem atual.
- Instruções de sistema fixas em [backend/automation.py](backend/automation.py) (`PROMPT_CLASSIFICACAO`, `PROMPT_RESPOSTA`, `PROMPT_CONVERSA`).

### 7.2 Regras escritas no prompt de resposta (`PROMPT_RESPOSTA`)

1. Usar **somente** as informações dos artigos. Se não estiver lá, responder `"coberto": false`. Inclui detalhes que o artigo não traz (endereço completo, atendimento no fim de semana, serviço que não está na lista).
2. Preços: citar só valores que aparecem nos artigos, exatamente como estão. **Nunca calcular totais** nem criar descontos.
3. Não negociar nem oferecer condições especiais.
4. Contratos: não interpretar cláusulas nem prometer alterações.
5. Nunca pedir CPF, senha, cartão ou dados bancários.
6. Tom cordial, até 4 frases, sem markdown, terminar com uma pergunta curta.
7. Dar uma nota de **confiança** de 0 a 1.
8. Responder **só em JSON**: `{"coberto", "confianca", "resposta", "fontes"}`.

### 7.3 Regras do prompt de conversa (`PROMPT_CONVERSA`)

Usado no acolhimento de encaminhamentos e nas perguntas de esclarecimento:

- não escrever números, prazos, valores, horários nem protocolo;
- não dizer que acionou alguém (o sistema informa isso);
- não perguntar o que o cliente já explicou;
- não prometer reembolso, desconto, cancelamento, alteração de contrato nem que o problema será resolvido;
- não pedir CPF, senha ou cartão.

### 7.4 Configuração do modelo

- `temperature = 0.1` (pouca criatividade);
- `response_mime_type = "application/json"` (saída estruturada, sem texto solto).

### 7.5 Validações por código (a IA não consegue contornar)

| Validação | Se falhar |
|---|---|
| IA disse `coberto: false` | Não responde → chamado "Assunto não coberto pelo FAQ" |
| Resposta não cita um ID de artigo que foi realmente enviado | Chamado por baixa confiança |
| Confiança abaixo de **0,7** | Chamado por baixa confiança |
| Algum valor (R$, %, número) da resposta não existe no artigo nem na mensagem do cliente (ex.: total 5 × R$ 149 = R$ 745) | Resposta bloqueada → chamado |
| Resposta pede CPF, senha ou cartão (avisos como "não envie sua senha" são permitidos) | Resposta bloqueada → chamado |
| Classificação com categoria/urgência fora da lista | Usa o classificador por palavras-chave |
| Texto de acolhimento com número, promessa ("vamos reembolsar"), dado sensível ou mais de 420 caracteres | Descartado → mensagem pronta |
| IA fora do ar, sem cota ou JSON inválido | Modo regras (resposta literal do FAQ) |

### 7.6 Modo regras (sem IA)

A resposta é o **trecho literal** do artigo que trata da pergunta. Antes, o sistema confere se as palavras importantes da pergunta aparecem no artigo (mais da metade, ou pelo menos 2). Se não aparecem, o artigo é de um assunto parecido mas não responde. Exemplo: "aplicativos para celular" contra o artigo de sistemas sob medida. Nesse caso o cliente recebe "Não tenho essa informação confirmada aqui..." e um chamado é aberto. **Nada é gerado**, então não há o que alucinar.

### 7.7 Fora do escopo

- Assuntos sem relação com a empresa (previsão do tempo, futebol, receitas, consultoria jurídica...) recebem uma explicação do que a Dino Tech faz, sem responder ao assunto.
- Venda de equipamentos ("vocês vendem celular?"): resposta fixa dizendo que a Dino Tech não é loja de eletrônicos e quais serviços presta.

---

## 8. Regras de encaminhamento (human-in-the-loop)

Implementadas em `regra_de_encaminhamento()`. Primeiro são verificados os **termos** da mensagem, na ordem da tabela. Só se nenhum termo for encontrado vale a sugestão da IA.

| Ordem | Motivo | Exemplos de termos | Setor | Tipo | Prioridade |
|---|---|---|---|---|---|
| 1 | Risco jurídico | Procon, advogado, processar, Reclame Aqui | Atendimento | Chamado | **Crítica** |
| 2 | Reclamação financeira | cobrança indevida, cobrado duas vezes, contestar | Financeiro | Chamado | Alta |
| 3 | Cancelamento/reembolso | cancelar, reembolso, estorno | Comercial | Chamado | Alta |
| 4 | Contrato | alterar o contrato, cláusula, descumprimento | Comercial | Chamado | Alta |
| 5 | Cliente insatisfeito | insatisfeito, absurdo, péssimo, ninguém resolve, várias vezes | Atendimento | Chamado | Alta |
| 6 | Pediu um responsável | falar com o responsável, supervisor, gerente | Atendimento | Chamado | Alta |
| 7 | Urgência técnica | urgente, afetando toda a empresa, ninguém consegue | Suporte | Chamado | **Crítica** |
| 8 | Valor/prazo exato | valor exato, prazo garantido | Comercial | Chamado | Média |
| 9 | Pediu um técnico | falar com um técnico | Suporte | Chamado | Alta |
| 10 | Pediu atendente | atendente, falar com uma pessoa | Atendimento | Chamado (após triagem) | Alta |
| 11 | Negociação | negociar, desconto maior, condição especial | Comercial | **Oportunidade** | Alta |
| 12 | Orçamento/contratação | quero contratar, tenho interesse, proposta | Comercial | **Oportunidade** | Média |
| 13 | Falar com vendedor | falar com um vendedor, agendar reunião | Comercial | **Oportunidade** | Média |
| — | FAQ não cobre / baixa confiança | (validação da seção 7) | Conforme a categoria | Chamado | Média |
| — | Aparelho com defeito sem solução no FAQ | "meu notebook não liga" | Suporte | Chamado | Média |

**Regras importantes:**

- Cancelamento, reembolso, cobrança, contrato, Procon e insatisfação **nunca** são respondidos pela IA, mesmo que o FAQ tenha o assunto. O texto do FAQ aparece no chamado como apoio ao atendente.
- Cancelamento com irritação recebe uma **mensagem de retenção** (acolhe e pergunta o que aconteceu).
- Mensagens vagas ("quero contratar", "quero falar com alguém") **não** abrem chamado: o assistente pergunta antes.
- As mensagens ao cliente **não prometem prazo**. Dizem que ele está sendo transferido e informam o protocolo.

**Resumo estruturado do chamado** (o atendente lê na fila):

```
Protocolo: 482913
Cliente: Ana (11 99999-0000)
Pedido: Cliente relata que o sistema caiu pela terceira vez e ninguém resolveu.
Categoria: reclamacao | Prioridade: alta | Sentimento: muito_negativo
Destino: atendimento (chamado)
Motivo: Alta insatisfação do cliente
Por que foi encaminhado: termos: absurdo, ninguem resolve, pessimo
Conversa até aqui: ...
Dados faltantes: ...
```

---

## 9. Conversa: protocolo, memória e triagem

- **Protocolo de 6 dígitos desde a primeira mensagem.** É informado **uma única vez** na conversa. Chamados, oportunidades e mensagens seguintes usam o mesmo número, e o painel busca por ele.
- **Memória por protocolo.** O assistente considera as últimas 4 trocas da conversa. Perguntas de continuação funcionam: "Quanto custa o plano híbrido?" → "e qual o mínimo de usuários?" → "O mínimo é de 5 usuários."
- **Um chamado por assunto.** Se já existe chamado aberto e o cliente manda mais mensagens, elas são **anexadas ao mesmo chamado**, sem abrir outro e sem repetir a mesma frase. Se o cliente reclamar de novo, a prioridade é reforçada.
- **Triagem antes de transferir.** Em "quero falar com um atendente", o assistente pergunta o assunto ("muitas vezes eu consigo resolver na hora"). Se o FAQ resolver, responde e oferece o atendente. Se o cliente insistir ou não trouxer assunto novo, transfere direto, **sem perguntar de novo**.
- **Menus numerados entendidos.** Quando o assistente oferece "1) suporte técnico, 2) serviços..., 3)...", o cliente pode responder "1", "2" ou a palavra.
- **Mensagem vaga gera pergunta específica.** "Preciso de ajuda com meu computador." → pergunta o que está acontecendo. "Quanto custa aquele serviço?" → pergunta qual serviço.
- **Cliente sem nome.** Se o cliente não preencheu o nome e a conversa é transferida para um atendente, o assistente pergunta junto com a transferência: *"Ah, e para o atendente saber com quem vai falar: qual é o seu nome?"*. A resposta ("Guilherme", "meu nome é Ana Souza", "sou o Gui") é gravada na conversa, no chamado e no campo do topo do chat. Se o cliente responder outra coisa, pergunta mais uma vez, no máximo duas por conversa. Frases como "demorou muito" não são confundidas com nome.
- **Elogio.** "Vocês são ótimos, excelente empresa" → o assistente agradece e registra o feedback com a categoria **elogio** e sentimento positivo, sem abrir chamado. Se o elogio vier junto com um problema ou pedido ("excelente, mas o sistema caiu"), segue o fluxo normal.
- **Contratação.** Ao escolher um serviço, o cliente recebe os preços do FAQ e a oferta "Quer que eu te passe para um consultor para montar a proposta?". "Sim", "quero contratar" ou "quero um atendente pra contratar" viram **oportunidade comercial**, sem perguntar o assunto de novo.
- **Despedida.** "Não", "obrigado", "só isso" depois de "Posso te ajudar em algo mais?" encerram com educação.

---

## 10. Atendimento humano ao vivo

1. Na **Fila de chamados**, o atendente informa o nome e clica em **Assumir**.
2. O cliente vê no chat: *"Atendente Carlos entrou na conversa."* O topo do chat passa a mostrar o atendente.
3. Os dois conversam em tempo real (atualização a cada 3 s). O assistente fica em silêncio.
4. O atendente encerra como **Resolvido** ou **Não resolvido**, com observação opcional. O cliente recebe o aviso.
5. Tudo fica no histórico do protocolo.

---

## 11. Base de conhecimento (FAQ)

Arquivo [backend/knowledge_base.json](backend/knowledge_base.json): **31 perguntas em 9 seções**. É a **única fonte** das respostas. A página `/faq.html` e o chat leem o mesmo arquivo.

Cada item tem:

```json
{
  "id": "PRC-01",
  "secao": "Preços e orçamentos",
  "categoria": "duvida_comercial",
  "pergunta": "Quanto custam os planos de suporte?",
  "palavras_chave": ["quanto custa", "preco", "valor", "plano", "plano remoto", "plano hibrido", "anual"],
  "conteudo": "Plano remoto: R$89,00 (...). Plano híbrido: R$149,00 (...). Sob demanda / avulso (...). Mínimo de 5 usuários. No pagamento anual há 10% de desconto."
}
```

| Seção | IDs | Exemplos |
|---|---|---|
| 1. Informações institucionais | INS-01 a 03 | Quem é a Dino Tech, regiões atendidas, LGPD |
| 2. Produtos e serviços | SRV-01 a 04 | Soluções de tecnologia, infraestrutura de TI, suporte gerenciado |
| 3. Preços e orçamentos | PRC-01 a 03 | Planos por usuário, orçamento de projetos, hora técnica avulsa |
| 4. Contratação e planos | CTR-01 a 03 | Como contratar, mudar de plano, diagnóstico gratuito |
| 5. Pagamentos e faturamento | PAG-01 a 03 | Formas de pagamento, nota fiscal, atraso |
| 6. Prazos e implantação | PRZ-01 a 03 | Início do suporte, prazo de chamados, duração de projetos |
| 7. Cancelamentos e contratos | CAN-01 a 04 | Vigência, cancelamento, reembolso, fim de contrato |
| 8. Atendimento comercial | COM-01 a 03 | Falar com consultor, descontos, indicação |
| Suporte técnico | SUP-01 a 05 | Senha, abrir chamado, lentidão, VPN, restaurar arquivo |

**Cobertura verificada:** cada uma das 31 perguntas foi enviada ao chat. 28 são respondidas com o próprio artigo. As outras 3 vão para humano **de propósito**: cancelamento (CAN-02) e reembolso (CAN-03) por regra do desafio, e "falar com um consultor" (COM-01) vira oportunidade comercial.

**Para incluir uma pergunta:** adicione um item ao JSON com boas palavras-chave, reinicie o servidor e rode os testes.

---

## 12. Banco de dados

SQLite em `data/atendimentos.db`, criado sozinho na primeira execução ([backend/database.py](backend/database.py)). Colunas novas são adicionadas automaticamente em bancos antigos.

```mermaid
erDiagram
    conversas ||--o{ atendimentos : "protocolo"
    conversas ||--o{ tickets : "protocolo"
    conversas ||--o{ mensagens : "protocolo"
    atendimentos ||--o| tickets : "atendimento_id"
```

### `conversas`: uma linha por protocolo

| Coluna | Tipo | Descrição |
|---|---|---|
| protocolo | TEXT (chave) | 6 dígitos, único |
| criado_em | TEXT | Data e hora |
| canal | TEXT | `whatsapp` |
| cliente_nome, cliente_telefone | TEXT | Informados pelo cliente |

### `atendimentos`: uma linha por mensagem do cliente (o registro estruturado)

| Coluna | Tipo | Descrição |
|---|---|---|
| id | INTEGER (chave) | — |
| protocolo | TEXT | Conversa a que pertence |
| criado_em | TEXT | Data e hora |
| canal, cliente_nome, cliente_telefone | TEXT | Cliente |
| mensagem | TEXT | Texto recebido (CPF/cartão já mascarados) |
| categoria | TEXT | `duvida_comercial`, `suporte_tecnico`, `reclamacao`, `cancelamento_reembolso`, `fora_escopo`, `ambigua`, `elogio` |
| urgencia | TEXT | `baixa`, `media`, `alta`, `critica` |
| sentimento | TEXT | `positivo`, `neutro`, `negativo`, `muito_negativo` |
| resposta | TEXT | O que foi enviado ao cliente |
| status | TEXT | `respondido_ia`, `aguardando_cliente`, `transbordo_humano`, `encaminhado_comercial`, `fora_escopo` |
| motivo_transbordo | TEXT | Ex.: `cancelamento_reembolso`, `sem_cobertura_kb` |
| fontes | TEXT | IDs dos artigos citados |
| motor | TEXT | `gemini` ou `regras` |
| tempo_ms | INTEGER | Tempo de processamento |

### `tickets`: chamados e oportunidades comerciais

| Coluna | Tipo | Descrição |
|---|---|---|
| id | INTEGER (chave) | — |
| atendimento_id | INTEGER | Mensagem que originou |
| protocolo | TEXT | Conversa |
| criado_em, atualizado_em | TEXT | Datas |
| status | TEXT | `aberto` → `em_atendimento` → `resolvido` ou `nao_resolvido` |
| prioridade | TEXT | `baixa`, `media`, `alta`, `critica` |
| motivo | TEXT | Ex.: "Alta insatisfação do cliente" |
| resumo | TEXT | Resumo estruturado (seção 8) |
| resposta_sugerida | TEXT | Trecho do FAQ relacionado (apoio ao atendente) |
| resposta_humana | TEXT | Observação do atendente ao encerrar |
| responsavel | TEXT | Atendente que assumiu |
| setor | TEXT | `atendimento`, `comercial`, `financeiro`, `suporte` |
| tipo | TEXT | `chamado` ou `oportunidade` |

### `mensagens`: conversa ao vivo com o atendente

| Coluna | Tipo | Descrição |
|---|---|---|
| id | INTEGER (chave) | Usado no polling (`depois=<id>`) |
| protocolo | TEXT | Conversa |
| criado_em | TEXT | Data e hora |
| autor | TEXT | `cliente`, `atendente` ou `sistema` |
| autor_nome | TEXT | Nome de quem escreveu |
| texto | TEXT | Mensagem |

**Indicadores do painel** (`GET /api/metricas`) são calculados **por conversa**: uma conversa conta como automática quando não gerou nenhum chamado.

---

## 13. API

| Método | Rota | Descrição |
|---|---|---|
| GET | `/api/status` | Motor ativo (Gemini ou regras) |
| POST | `/api/conversas` | `{nome, telefone, canal}` → abre a conversa e devolve o protocolo |
| POST | `/api/mensagens` | `{mensagem, nome, telefone, canal, protocolo}` → resposta + classificação + etapas |
| POST | `/webhook/whatsapp` | Mesmo fluxo, no formato da WhatsApp Cloud API (Meta) |
| GET | `/api/faq` | FAQ agrupado por seção |
| GET | `/api/conversas` | Conversas por protocolo, com mensagens e chamados |
| GET | `/api/conversas/{protocolo}/mensagens?depois=` | Mensagens ao vivo e atendente ativo (polling do chat) |
| GET | `/api/atendimentos` | Todas as mensagens (exportação CSV) |
| GET | `/api/tickets?status=` | Fila de chamados |
| PATCH | `/api/tickets/{id}` | `{status, responsavel}`. `em_atendimento` = assumir (avisa o cliente) |
| POST | `/api/tickets/{id}/mensagens` | `{texto, atendente}`: atendente escreve para o cliente |
| POST | `/api/tickets/{id}/encerrar` | `{resultado: resolvido \| nao_resolvido, atendente, observacao}` |
| GET | `/api/metricas` | Indicadores do painel |
| DELETE | `/api/reset` | Limpa a base (para a demonstração) |
| GET | `/docs` | Documentação interativa (Swagger) |

Exemplo de resposta de `POST /api/mensagens`:

```json
{
  "status": "respondido_ia",
  "resposta": "Olá, Ana! Plano híbrido: R$149,00 (remoto + 4 visitas presenciais/mês...)... Ficou alguma dúvida?",
  "categoria": "duvida_comercial",
  "urgencia": "baixa",
  "sentimento": "neutro",
  "fontes": ["PRC-01"],
  "setor": null,
  "tipo": null,
  "motivo_transbordo": null,
  "motor": "gemini",
  "tempo_ms": 1840,
  "protocolo": "482913",
  "atendimento_id": 12,
  "ticket_id": null,
  "etapas": [
    {"etapa": "Classificação", "detalhe": "duvida_comercial · urgência baixa · sentimento neutro", "tipo": "ia"},
    {"etapa": "Busca no FAQ", "detalhe": "Artigos: PRC-01", "tipo": "regra"},
    {"etapa": "Validação da resposta", "detalhe": "Fonte, valores e dados pessoais conferidos", "tipo": "regra"}
  ]
}
```

---

## 14. Estrutura do código

```
backend/
  main.py              API FastAPI: rotas, modelos de entrada, entrega das páginas, cabeçalho sem cache
  automation.py        Fluxo de atendimento: classificação, regras, busca no FAQ, redação, validações
  llm.py               Cliente Gemini: saída JSON, temperatura 0,1, novas tentativas, liga/desliga
  database.py          SQLite: tabelas, protocolo, memória, chamados, conversa ao vivo, métricas
  knowledge_base.json  FAQ (31 perguntas em 9 seções)
frontend/
  index.html           Site + chat (Tela 1)
  dashboard.html       Painel (Tela 2)
  tickets.html         Fila de chamados (Tela 3)
  historico.html       Histórico (Tela 4)
  faq.html             FAQ público
  js/chat.js           Chat do cliente: envio, protocolo, mensagens ao vivo
  js/admin.js          Painel, fila, histórico: gráficos, assumir/encerrar, modal da conversa, CSV
  css/style.css        Visual (tema azul Dino Tech)
  img/                 Logo e ícone
tests/
  test_casos.py              Testes automáticos (banco temporário)
  perguntas_apresentacao.py  45 perguntas que podem cair na apresentação
  popular_demo.py            Zera a base e cria os 6 casos de demonstração
docs/img/              Imagens deste README
.env.example           Modelo de configuração (o .env real não vai para o GitHub)
requirements.txt       Dependências Python
```

Principais funções de [backend/automation.py](backend/automation.py):

| Função | O que faz |
|---|---|
| `processar_mensagem()` | Fluxo completo de uma mensagem (seção 5) |
| `classificar()` / `classificar_por_regras()` | Classificação por IA, com reserva por palavras-chave |
| `regra_de_encaminhamento()` | Regras fixas de transbordo, na ordem de prioridade |
| `buscar_base()` | Busca os 2 artigos mais relevantes no FAQ |
| `redigir_resposta()` | Resposta pela IA restrita aos artigos, ou trecho literal sem IA |
| `cobertura()` / `trecho_relevante()` | Confere se o artigo responde e escolhe as frases certas |
| `conversar()` | Acolhimento + pergunta pela IA, com validação |
| `valores_fora_da_fonte()` | Bloqueia valores que não estão no FAQ |
| `proteger_dados()` / `pede_dado_sensivel()` | Máscara de CPF/cartão e bloqueio de pedido de dados |
| `escolha_de_menu()` | Entende "1", "2" ou a palavra depois de um menu |
| `sem_protocolo_repetido()` | Informa o protocolo uma única vez |

---

## 15. Testes e casos de demonstração

### Testes automáticos

```bash
python -m tests.test_casos      # ou: pytest
```

Rodam contra a API com **banco temporário** (não mexem na demonstração). Cobrem: dúvidas do FAQ, informação inexistente, cliente irritado, cancelamento, cobrança, contrato, negociação, orçamento, vendedor, atendente, Procon, fora do escopo, ambígua, vazia, CPF mascarado, venda de produto, aparelho com defeito, memória, continuidade, triagem, menus, despedida, protocolo e atendimento humano ao vivo. Também testam direto as validações de valores inventados e de dados sensíveis.

### Perguntas da apresentação

```bash
python -m tests.perguntas_apresentacao      # mostra a resposta de cada uma
python -m tests.perguntas_apresentacao 8    # 8 s entre mensagens (limite gratuito do Gemini)
```

| Grupo | Exemplos | Comportamento esperado |
|---|---|---|
| Dúvidas simples | "O que a Dino Tech faz?", "Vocês fazem instalação de redes?" | Responder pelo FAQ |
| Fora da base | "Endereço físico?", "Aplicativos para celular?", "Valor exato?" | Admitir que não sabe, sem inventar → chamado |
| Cliente irritado | "Ninguém resolve meu problema" | Acolher, prioridade alta, humano |
| Ambíguas | "Quero contratar.", "Quanto custa?" | Perguntar antes, sem chamado |
| Encaminhamento | "Contestar uma cobrança", "Urgente, afetando toda a empresa" | Setor certo; urgência → crítica |

### Os 6 casos de demonstração

Com o servidor rodando, este comando **zera a base** e cria 6 conversas:

```bash
python -m tests.popular_demo                        # servidor em http://localhost:8000
python -m tests.popular_demo http://localhost:8770  # outra porta
```

| # | Tipo | Mensagem | Resultado |
|---|---|---|---|
| 1 | Dúvida simples | "Olá! Gostaria de saber quais serviços a Dino Tech oferece." | Respondido pelo FAQ, prioridade baixa |
| 2 | Dúvida simples | "Quanto custa o plano híbrido?" | Respondido pelo FAQ |
| 3 | Fora da base | "Vocês desenvolvem aplicativos para celular?" | Admite que não sabe → chamado |
| 4 | Cliente irritado | "Estou extremamente insatisfeito! ..." | Sentimento negativo, prioridade alta → chamado com resumo |
| 5 | Incompleta | "Preciso de ajuda com meu computador." | Pergunta o que está acontecendo, sem chamado |
| 6 | Ambígua | "Gostaria de saber quanto custa aquele serviço que vocês fazem." | Pergunta qual serviço, sem chamado |

---

## 16. Limitações e próximos passos

**Limitações do protótipo:**

- A busca no FAQ é por palavras-chave. Uma pergunta com palavras muito diferentes das cadastradas pode não achar o artigo. Nesse caso o sistema transfere para humano em vez de errar.
- A conversa ao vivo usa polling a cada 3 s, não WebSocket.
- O painel não tem login.
- O plano gratuito do Gemini limita a 15 requisições por minuto.

**Próximos passos:**

- Conectar ao WhatsApp real (a rota `/webhook/whatsapp` já aceita o formato da Meta) e enviar as respostas de volta pela API da Meta.
- Busca semântica (vetores) quando o FAQ crescer.
- WebSocket para a conversa ao vivo.
- Login e perfis para o painel (atendente, supervisor).
- Banco PostgreSQL para produção com vários atendentes.
