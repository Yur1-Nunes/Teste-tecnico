// Chat do site: simula mensagens de clientes chegando pelo WhatsApp.
const $ = (s) => document.querySelector(s);
const body = $("#chatBody");

// Casos de teste do desafio — um clique envia a mensagem.
const CASOS = [
  ["💰 Dúvida simples", "Quanto custa o plano Profissional? Tem desconto no pagamento anual?"],
  ["🔑 Suporte", "Esqueci minha senha e não consigo acessar minha conta"],
  ["☁️ Nuvem", "Vocês fazem migração para a nuvem AWS?"],
  ["⏱️ SLA", "Qual o prazo de atendimento de um chamado?"],
  ["🤝 Negociação", "Se eu fechar com 50 usuários, consigo um desconto maior?"],
  ["📝 Orçamento", "Quero contratar o suporte gerenciado para minha empresa de 20 funcionários."],
  ["📅 Vendedor", "Quero falar com um vendedor, por favor."],
  ["💳 Cobrança", "Fui cobrado duas vezes na fatura deste mês."],
  ["📄 Contrato", "Quero alterar o contrato para incluir mais uma filial."],
  ["🔒 CPF", "Meu CPF é 123.456.789-09 e esqueci minha senha."],
  ["❓ Fora da base", "Vocês têm aplicativo para iPhone?"],
  ["😡 Cliente irritado", "ABSURDO! Pela terceira vez o sistema caiu e ninguém resolve. Péssimo serviço!!!"],
  ["↩️ Cancelamento", "Quero cancelar minha assinatura e pedir reembolso do mês."],
  ["🤔 Ambígua", "oi, não funciona"],
  ["🌦️ Fora de escopo", "Qual a previsão do tempo pra amanhã?"],
  ["⚖️ Procon", "Vou abrir reclamação no Procon se não resolverem a cobrança em duplicidade."],
  ["∅ Vazia", "   "],
];

const hora = () => new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const ROTULO_STATUS = {
  respondido_ia: "✅ Respondido pela IA",
  transbordo_humano: "🙋 Encaminhado a humano",
  aguardando_cliente: "💬 Pedido de esclarecimento",
  fora_escopo: "🚫 Fora do escopo",
  encaminhado_comercial: "💼 Oportunidade comercial",
};

function bolha(html, tipo) {
  const div = document.createElement("div");
  div.className = `msg ${tipo}`;
  div.innerHTML = `${html}<time>${hora()}</time>`;
  body.appendChild(div);
  body.scrollTop = body.scrollHeight;
  return div;
}

function respostaBot(r) {
  const etapas = r.etapas
    .map((e) => `<div><span class="k ${e.tipo}">${e.tipo === "ia" ? "IA" : "REGRA"}</span><span><b>${esc(e.etapa)}:</b> ${esc(e.detalhe)}</span></div>`)
    .join("");
  bolha(
    `${esc(r.resposta)}
<div class="trace">
  <div class="tags">
    <span class="chip st-${r.status}">${ROTULO_STATUS[r.status] || r.status}</span>
    <span class="chip">${esc(r.categoria)}</span>
    <span class="chip ${r.urgencia}">urgência ${esc(r.urgencia)}</span>
    <span class="chip">${r.tempo_ms} ms · ${esc(r.motor)}</span>
  </div>
  ${etapas}
</div>`,
    "in"
  );
}

async function enviar(texto) {
  bolha(esc(texto.trim() || "(mensagem vazia)"), "out");
  const typing = document.createElement("div");
  typing.className = "typing";
  typing.innerHTML = "<i></i><i></i><i></i>";
  body.appendChild(typing);
  body.scrollTop = body.scrollHeight;
  try {
    const res = await fetch("/api/mensagens", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mensagem: texto, nome: $("#nome").value, telefone: $("#telefone").value, canal: "whatsapp" }),
    });
    if (!res.ok) throw new Error(res.status);
    respostaBot(await res.json());
  } catch (e) {
    bolha("⚠️ Não foi possível conectar ao servidor. Ele está rodando? (uvicorn backend.main:app)", "sys");
  } finally {
    typing.remove();
  }
}

$("#form").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = $("#texto").value;
  $("#texto").value = "";
  enviar(t);
});

CASOS.forEach(([rotulo, texto]) => {
  const b = document.createElement("button");
  b.textContent = rotulo;
  b.title = texto;
  b.onclick = () => enviar(texto);
  $("#quick").appendChild(b);
});

const toggle = () => {
  document.body.classList.toggle("chat-open");
  if (document.body.classList.contains("chat-open")) $("#texto").focus();
};
$("#fab").onclick = toggle;
$("#btnClose").onclick = toggle;
$("#chkTrace").onchange = (e) => document.body.classList.toggle("show-trace", e.target.checked);

// Atalhos para a apresentação: index.html#chat abre o chat; #chat-trace já mostra os bastidores.
if (location.hash.startsWith("#chat")) toggle();
if (location.hash === "#chat-trace") {
  $("#chkTrace").checked = true;
  document.body.classList.add("show-trace");
}
// roda do mouse rola a fileira de casos de teste na horizontal
$("#quick").addEventListener("wheel", (e) => { if (e.deltaY) { e.preventDefault(); e.currentTarget.scrollLeft += e.deltaY; } }, { passive: false });

// Cliente simulado: a cada visita sorteia um nome e telefone fictícios (telefone novo = conversa nova).
const NOMES = ["Ana Ribeiro", "Bruno Carvalho", "Camila Duarte", "Diego Martins", "Eduarda Lima", "Felipe Rocha",
  "Gabriela Nunes", "Henrique Alves", "Isabela Costa", "João Pereira", "Larissa Mendes", "Lucas Ferreira",
  "Marina Teixeira", "Otávio Barros", "Patrícia Gomes", "Rafael Moreira", "Sofia Cardoso", "Thiago Azevedo"];
function novoCliente() {
  const nome = NOMES[Math.floor(Math.random() * NOMES.length)];
  const ddd = [11, 19, 21, 31, 41, 51, 61, 71][Math.floor(Math.random() * 8)];
  const num = () => String(Math.floor(Math.random() * 10000)).padStart(4, "0");
  $("#nome").value = nome;
  $("#telefone").value = `+55 ${ddd} 9${num()}-${num()}`;
  body.querySelectorAll(".msg:not(:first-child), .typing").forEach((el) => el.remove());
}
$("#btnNovoCliente").onclick = novoCliente;
novoCliente();
