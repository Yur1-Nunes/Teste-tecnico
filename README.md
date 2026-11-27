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

> A conta gratuita do Gemini permite **15 requisições por minuto** (cada mensagem usa até 2). Acima disso, ou sem chave, **o sistema continua funcionando** em modo *regras* (modo de reserva determinístico). Na apresentação isso é uma garantia: queda da API de IA não derruba o atendimento.
>
> Para desligar a IA sem apagar a chave, use `IA_ATIVA=false` no `.env` (e `true` para religar); reinicie o servidor depois de mudar.

### As 4 telas

| Tela | URL | O que mostra |
|---|---|---|
| 1. Site + chat | `/index.html` (`#chat` abre o chat direto) | Página da empresa com o balão do WhatsApp. O cliente informa o próprio nome (e, opcionalmente, o telefone); ↻ começa uma conversa nova. O chat tem botões com os casos de teste. Abrindo `/index.html#chat-trace`, cada resposta mostra os bastidores (etapas marcadas como **IA** ou **REGRA**). |
| 2. Painel | `/dashboard.html` | Total, taxa de automação, transbordos, chamados pendentes, tempo médio e gráficos por categoria, urgência, situação e motivo. |
| 3. Fila de chamados | `/tickets.html` | **Atendimento humano ao vivo:** o atendente informa o nome e clica em *Assumir*; o cliente vê "Atendente <nome> entrou na conversa" e o topo do chat passa a mostrar o atendente. Os dois conversam em tempo real (o bot fica em silêncio) e o atendente encerra como **Resolvido** ou **Não resolvido**. |
| 4. Histórico | `/historico.html` | Uma linha por protocolo; ao clicar, abre a conversa completa (cliente e bot, com horário) e os chamados dela. Busca, filtros e exportação CSV (uma linha por mensagem). |
| FAQ público | `/faq.html` | As perguntas frequentes por categoria, com busca. É a mesma base que a IA consulta. |

| Painel | Fila de chamados |
|---|---|
| ![Painel](docs/img/dashboard.png) | ![Fila de chamados](docs/img/tickets.png) |

### Dados da demonstração (6 casos)

Com o servidor rodando, este comando **zera a base** e cria 6 conversas, uma por cliente, cobrindo os tipos exigidos no desafio:

```bash
python -m tests.popular_demo                       # servidor em http://localhost:8000
python -m tests.popular_demo http://localhost:8770 # outra porta
```

| # | Tipo | Mensagem | Resultado |
|---|---|---|---|
| 1 | Dúvida simples | "Olá! Gostaria de saber quais serviços a Dino Tech oferece." | Respondido pelo FAQ |
| 2 | Dúvida simples | "Quanto custa o plano Profissional?" | Respondido pelo FAQ |
| 3 | Fora da base | "Vocês desenvolvem aplicativos para celular?" | Admite que não sabe → chamado |
| 4 | Cliente irritado | "Estou extremamente insatisfeito! …" | Prioridade alta → chamado |
| 5 | Incompleta | "Preciso de ajuda com meu computador." | Pede detalhes, sem chamado |
| 6 | Ambígua | "Gostaria de saber quanto custa aquele serviço que vocês fazem." | Pergunta qual serviço, sem chamado |

### Casos de teste

```bash
python -m tests.test_casos      # ou: pytest
```

Roda os 21 cenários abaixo e mais 3 conversas de várias mensagens contra a API (com banco temporário, sem sujar a demo) e confere situação, categoria, setor, tipo, urgência e a fonte citada. Também testa direto as validações de valores inventados, pedidos de dado sensível e a máscara de CPF/cartão.

| # | Cenário | Mensagem | Resultado esperado |
|---|---|---|---|
| 1 | Dúvida simples | "Quanto custa o plano Profissional? Tem desconto no anual?" | Respondido pela IA (fonte PRC-01) |
| 2 | Suporte coberto | "Esqueci minha senha e não consigo acessar minha conta" | Respondido pela IA (fonte SUP-01) |
| 3–6 | Perguntas do FAQ | Nuvem AWS, prazo de chamado, fidelidade, atendimento avulso | Respondido pela IA (SRV-02, PRZ-02, CAN-01, PRC-03) |
| 7 | **Informação inexistente** | "Vocês têm aplicativo para iPhone?" | Chamado: *não coberto pelo FAQ* |
| 8 | **Cliente irritado** | "ABSURDO! … Péssimo serviço!!!" | Chamado, **alta**: *insatisfação* |
| 9 | Cancelamento | "Quero cancelar minha assinatura e pedir reembolso" | Chamado → **comercial**, alta |
| 10 | Reclamação financeira | "Fui cobrado duas vezes na fatura deste mês." | Chamado → **financeiro**, alta |
| 11 | Contrato | "Quero alterar o contrato para incluir mais uma filial." | Chamado → **comercial**, alta |
| 12 | **Negociação** | "Se eu fechar com 50 usuários, consigo um desconto maior?" | **Oportunidade comercial**, alta |
| 13 | Orçamento | "Quero contratar o suporte gerenciado para minha empresa…" | **Oportunidade comercial**, média |
| 14 | Falar com vendedor | "Quero falar com um vendedor, por favor." | **Oportunidade comercial**, média |
| 14b | **Pedir atendente** | "quero falar com um atendente" | Chamado → **atendimento** (não é vendedor) |
| 14c | **Pedir um responsável** | "Estou cansado de esperar. Quero falar com um responsável." | Chamado → atendimento, **alta** |
| 15 | Risco jurídico | "Vou abrir reclamação no Procon…" | Chamado, crítica |
| 16 | Fora do escopo | "Qual a previsão do tempo pra amanhã?" | Informa que precisa de atendimento especializado |
| 17 | **Ambígua** | "oi, não funciona" | Pede esclarecimento, sem chamado |
| 18 | **Entrada vazia** | mensagem só com espaços | Pede esclarecimento |
| 19 | **Dados pessoais** | "Meu CPF é 123.456.789-09 e esqueci minha senha." | CPF mascarado antes da IA e do banco; responde sobre a senha |

### Perguntas da apresentação (45)

```bash
python -m tests.perguntas_apresentacao        # mostra a resposta de cada uma
python -m tests.perguntas_apresentacao 8      # com 8 s de pausa entre mensagens (limite gratuito do Gemini)
```

As 40 perguntas que podem cair na apresentação, divididas em 5 grupos, com o comportamento esperado conferido automaticamente:

| Grupo | Exemplos | Comportamento esperado | Como o sistema faz |
|---|---|---|---|
| 1. Dúvidas simples (8) | "O que a Dino Tech faz?", "Vocês fazem instalação de redes?" | Responder com base no FAQ | Busca no FAQ + resposta da IA citando o artigo |
| 2. Fora da base (8) | "Endereço físico?", "Aplicativos para celular?", "Valor exato?", "Prazo garantido?" | Admitir que não sabe, sem inventar | IA indica "não coberto" (ou, sem IA, a pergunta não bate com o artigo) → "Não tenho essa informação confirmada…" + chamado. Valor/prazo exato → consultor |
| 3. Cliente irritado (7) | "Ninguém resolve meu problema", "Quero registrar uma reclamação" | Cordialidade + humano | Prioridade **alta**: transferido para um responsável; ameaça de cancelar vira mensagem de retenção |
| 4. Ambíguas (10) | "Quero contratar.", "Quanto custa?", "Quero falar com alguém." | Pedir esclarecimento, **sem abrir chamado** | Mensagem sem nenhuma palavra específica → pergunta direcionada ("Qual serviço você procura…?") |
| 5. Encaminhamento (7) | "Contestar uma cobrança", "Falar com um técnico", "Urgente, afetando toda a empresa" | Humano/comercial no setor certo | Financeiro, comercial (oportunidade), suporte; urgência → crítica |

Os mesmos casos estão como botões dentro do chat, para a demonstração ao vivo.

---

## Conversa: memória e continuidade

- **Acolher e entender antes de encaminhar:** nos encaminhamentos, mensagens vagas e assuntos fora do escopo, a IA escreve um acolhimento com as palavras do cliente e **uma pergunta para entender o problema** ("o que aconteceu?", "desde quando?"). Os **fatos** (protocolo, setor, prazo) são sempre acrescentados por regra: a IA é proibida de escrever números, prazos, valores, promessas de reembolso/desconto ou de pedir dados sensíveis. Se escrever, a mensagem é descartada e entra o texto pronto.
  > **Cliente:** Estou muito insatisfeito com o atendimento de vocês!
  > **Bot:** Eu entendo perfeitamente a sua insatisfação com o atendimento. Vou te transferir agora para um responsável da nossa equipe, com prioridade (protocolo 482913). O que aconteceu para você se sentir assim?
- **Cliente insatisfeito ou que pede um responsável** vira prioridade **alta** e é transferido para um responsável. A prioridade desses casos segue a política da empresa e não é alterada pela IA; **crítica** fica reservada a risco jurídico (Procon) e a problema técnico que para a empresa. O resumo do chamado registra os sinais que motivaram o encaminhamento (ex.: "insatisfeito, ninguém resolve, várias vezes").
- **Conversar antes de encaminhar:** em "quero falar com um atendente", o bot primeiro pergunta o assunto ("muitas vezes eu consigo resolver na hora"); se o FAQ resolve, responde e se oferece para chamar o atendente; se o cliente insiste ou não traz assunto novo, aí chama. Em "quero cancelar", o pedido fica registrado para a equipe (análise humana obrigatória), mas o bot pergunta o que aconteceu e, se o motivo for algo que o FAQ resolve, já ajuda. O chamado leva a conversa toda para o atendente.
- **Protocolo de 6 dígitos desde a primeira mensagem:** cada conversa recebe um protocolo (ex.: 482913) assim que o chat abre; pelo WhatsApp/webhook, ele vem já na primeira resposta. O mesmo número segue a conversa toda: chamados, oportunidades e mensagens seguintes usam esse protocolo, e a fila e o histórico do painel mostram e buscam por ele.
- **Memória:** o bot considera as últimas mensagens do mesmo cliente (mesmo telefone, última hora). Perguntas de continuação funcionam: "Quanto custa o Profissional?" → "e qual o mínimo de usuários?" → "O mínimo é de 5 usuários."
- **Um protocolo por assunto:** se o cliente já tem um chamado aberto e insiste ("quero falar agora"), a mensagem é **anexada ao mesmo protocolo**, sem abrir outro, e o cliente recebe o prazo atualizado.
- **Saudações** ("oi", "bom dia") recebem boas-vindas na hora, sem chamada de IA.
- **Pedido de atendente** ("quero falar com um atendente") vai para o setor de atendimento; só pedidos explícitos de vendedor viram oportunidade comercial.
- **Modo de reserva mais natural:** sem IA (ou acima do limite gratuito), a resposta é a frase do FAQ que trata da pergunta, não o artigo inteiro.

## Regras de comportamento da IA

Definidas pela empresa e implementadas como **regras fixas** (a IA não consegue contorná-las):

| Regra | Comportamento esperado | Como foi implementado |
|---|---|---|
| Informação inexistente | Não inventar respostas | Sem artigo no FAQ, ou IA indica `coberto: false` → chamado para humano |
| Preços | Nunca criar valores ou descontos | Validação compara todo valor da resposta (R$, %, números) com o artigo citado; valor que não existe no FAQ → resposta bloqueada |
| Negociação | Encaminhar para o comercial | Termos como "negociar", "desconto maior", "condição especial" → oportunidade comercial (alta) com mensagem fixa |
| Dados pessoais | Solicitar só o necessário | CPF e cartão são mascarados antes da IA e do banco; resposta que **peça** CPF, senha ou cartão é bloqueada |
| Reclamações financeiras | Encaminhar ao financeiro | "Cobrança indevida", "cobrado duas vezes", "valor errado" → chamado no setor financeiro (alta) |
| Cancelamentos | Chamado para análise humana | "Cancelar", "reembolso", "estorno" → chamado no comercial (alta) |
| Contratos | Não interpretar nem prometer alterações | Pedido de alteração/cláusula/descumprimento → chamado no comercial (alta); perguntas informativas usam só o texto do FAQ |
| Baixa confiança | Não responder automaticamente | A IA devolve `confianca` de 0 a 1; abaixo de **0,7** → chamado |
| Fora do escopo | Informar que precisa de atendimento especializado | Mensagem fixa, sem IA |
| Pedido de vendedor | Criar oportunidade comercial | "Falar com vendedor", "agendar reunião" → oportunidade comercial (média) |

### Quando a IA encaminha para um vendedor

| Prioridade | Situação | Exemplo |
|---|---|---|
| **Alta** | Negociação de valores, descontos ou condições especiais | "Consigo um desconto maior para 50 usuários?" |
| Média | Pedido de orçamento ou contratação | "Quero contratar o suporte gerenciado" |
| Média | Agendamento comercial / falar com vendedor | "Quero falar com um vendedor" |
| **Alta** | Reclamação ou problema financeiro/contratual/cancelamento | "Fui cobrado duas vezes" (vai ao **financeiro**), "Quero cancelar" (comercial) |

Cada encaminhamento vira um registro na fila com **setor de destino** (comercial, financeiro, suporte, atendimento) e **tipo** (chamado ou oportunidade comercial), além do resumo estruturado para quem vai atender. Quando a mensagem tem termos de mais de uma regra, vale a ordem: jurídico → financeiro → cancelamento → contrato → insatisfação → negociação → orçamento → agendamento. Termos detectados por regra sempre têm prioridade sobre a sugestão da IA.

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
> As mensagens de encaminhamento **não prometem prazo**: dizem que o cliente está sendo transferido para um atendente/consultor e informam o protocolo. A prioridade (crítica, alta, média, baixa) ordena a fila da equipe.

Para incluir uma pergunta, adicione um item ao JSON e reinicie o servidor. Rode os testes para conferir que a nova pergunta é encontrada.

---

## Arquitetura

```mermaid
flowchart LR
    WA[Cliente<br/>WhatsApp simulado] -->|POST /api/mensagens<br/>ou /webhook/whatsapp| API[FastAPI]
    API --> V[1. Validação + máscara<br/>de CPF/cartão · REGRA]
    V --> C[2. Classificação<br/>IA Gemini → reserva por REGRA]
    C --> R{3. Regras de encaminhamento<br/>REGRA}
    R -->|cancelamento, contrato, cobrança,<br/>Procon, insatisfação| T[Chamado p/ setor<br/>+ resumo estruturado]
    R -->|negociação, orçamento,<br/>falar com vendedor| OP[Oportunidade comercial]
    R -->|ambígua| ESC[Pede esclarecimento]
    R -->|fora de escopo| FE[Resposta padrão]
    R -->|segue| KB[4. Busca na base<br/>REGRA]
    KB -->|nada encontrado| T
    KB --> G[5. Redação da resposta<br/>IA restrita aos artigos]
    G --> VAL{6. Validação<br/>REGRA}
    VAL -->|fonte, valores, dados<br/>pessoais e confiança ok| OK[Resposta automática]
    VAL -->|não coberto, valor inventado<br/>ou baixa confiança| T
    T & OP & ESC & FE & OK --> DB[(7. SQLite)]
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
| Encaminhamento (cancelamento, contrato, cobrança, jurídico, insatisfação, vendedor) | **Regra** | Decisão de risco precisa ser previsível e auditável. Roda **sempre**, mesmo se a IA classificar diferente: a IA não consegue "desligar" um encaminhamento; ela só sugere quando nenhuma regra disparou. |
| Busca na base de conhecimento | Regra | Busca determinística por palavras-chave: dá para explicar exatamente por que um artigo foi escolhido. |
| Redação da resposta | **IA** | Transforma o artigo em resposta natural e personalizada. |
| Validação da resposta (fonte, valores, dados pessoais, confiança) | Regra | A saída da IA é conferida antes de chegar ao cliente. |
| Mensagem ao cliente em transbordo/escopo/ambígua | Regra | Textos fixos ("vou te transferir…" + protocolo), sem prazos: nunca prometemos algo que a IA inventou. |
| Registro e chamado | Regra | — |

### Como evitamos alucinações

1. **Contexto fechado (busca + geração restrita):** o Gemini recebe só os 1–2 artigos recuperados, nunca a base inteira nem conhecimento livre. As instruções enviadas ao modelo proíbem inventar preços, prazos, endereços e procedimentos.
2. **Saída estruturada:** `response_mime_type=application/json` com `{coberto, confianca, resposta, fontes}` e `temperature=0.1`.
3. **"Não sei" é uma resposta válida:** se a IA indica `coberto: false`, não respondemos; abrimos um chamado.
4. **Validação de citação:** a resposta precisa citar ao menos um ID de artigo que foi realmente enviado. Citação ausente ou inventada → tratada como não coberta → humano.
5. **Valores fora da lista são rejeitados:** categoria/urgência que não pertençam ao conjunto permitido derrubam para o classificador de regras.
6. **Regras de risco fora da IA:** cancelamento, reembolso, Procon e insatisfação nunca dependem do modelo.
7. **Resposta literal de reserva:** sem IA, a resposta é o texto do artigo da base, sem nenhuma geração.
8. **Valores conferidos:** todo R$, % ou número da resposta precisa existir no artigo citado (ou na mensagem do cliente). Um total calculado pela IA (ex.: 5 × R$ 149 = R$ 745) é bloqueado.
9. **Confiança mínima:** a IA dá uma nota de 0 a 1; abaixo de 0,7 a resposta não é enviada.

### Registro estruturado (SQLite, `data/atendimentos.db`)

- **atendimentos:** cliente (nome, telefone), canal, mensagem, categoria, urgência, sentimento, resposta enviada, situação (`respondido_ia`, `transbordo_humano`, `resolvido_humano`, `aguardando_cliente`, `fora_escopo`, `encaminhado_comercial`), motivo do encaminhamento, fontes citadas, motor (gemini/regras), tempo de processamento.
- **tickets (chamados e oportunidades):** setor de destino, tipo (`chamado` ou `oportunidade`), prioridade, motivo, resumo estruturado, trecho da base relacionado (apoio ao atendente), situação (`aberto` → `em_atendimento` → `resolvido`), responsável e resposta humana.

### API

| Método | Rota | Descrição |
|---|---|---|
| POST | `/api/conversas` | Abre uma conversa e devolve o protocolo de 6 dígitos |
| POST | `/api/mensagens` | `{mensagem, nome, telefone, canal, protocolo}` → processa e devolve resposta + registro das etapas |
| POST | `/webhook/whatsapp` | Mesmo fluxo, aceitando o formato de mensagem da WhatsApp Cloud API (Meta) |
| GET | `/api/faq` | FAQ agrupado por seção |
| GET | `/api/conversas` | Conversas agrupadas por protocolo, com mensagens e chamados |
| GET | `/api/atendimentos` | Todas as mensagens (exportação CSV) |
| GET | `/api/tickets?status=` | Fila de chamados |
| PATCH | `/api/tickets/{id}` | `{status, responsavel}`: `em_atendimento` = assumir (avisa o cliente) |
| POST | `/api/tickets/{id}/mensagens` | `{texto, atendente}`: atendente escreve para o cliente |
| POST | `/api/tickets/{id}/encerrar` | `{resultado: resolvido \| nao_resolvido, atendente, observacao}` |
| GET | `/api/conversas/{protocolo}/mensagens?depois=` | Mensagens ao vivo (o chat do cliente consulta a cada 3 s) |
| GET | `/api/metricas` | Indicadores do painel |
| DELETE | `/api/reset` | Limpa a base (para a demo) |
| GET | `/docs` | Documentação interativa da API, gerada pelo FastAPI |

---

## Próximos passos (fora do escopo do protótipo)

- Conectar ao WhatsApp real (a rota `/webhook/whatsapp` já aceita o formato da Meta) e enviar a resposta do atendente de volta ao cliente.
- Trocar a busca por palavras-chave por busca semântica (vetores) quando a base crescer.
- Memória de conversa por telefone (hoje cada mensagem é tratada isoladamente).
- Autenticação no painel administrativo.
