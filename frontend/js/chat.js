// Chat do site: simula mensagens de clientes chegando pelo WhatsApp.
const $ = (s) => document.querySelector(s);
const body = $("#chatBody");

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
  if (r.status === "com_atendente" || !r.resposta) return; // um atendente está na conversa: o bot não responde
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
    if (!protocolo) await iniciarConversa();
    const res = await fetch("/api/mensagens", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mensagem: texto,
        nome: $("#nome").value.trim() || null,
        telefone: $("#telefone").value.trim() || null,
        canal: "whatsapp",
        protocolo, // a conversa é identificada pelo protocolo (memória e chamados)
      }),
    });
    if (!res.ok) throw new Error(res.status);
    const r = await res.json();
    protocolo = r.protocolo || protocolo;
    // o cliente respondeu o nome ao assistente: preenche o campo do topo
    if (r.nome_cliente && !$("#nome").value.trim()) $("#nome").value = r.nome_cliente;
    respostaBot(r);
  } catch (e) {
    bolha("⚠️ Não foi possível conectar ao servidor. Ele está rodando? (uvicorn backend.main:app)", "sys");
  } finally {
    typing.remove();
  }
}

$("#form").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = $("#texto").value;
  if (!t.trim()) return; // não envia mensagem vazia (ex.: Enter sem querer)
  $("#texto").value = "";
  enviar(t);
});

const toggle = () => {
  document.body.classList.toggle("chat-open");
  if (document.body.classList.contains("chat-open")) $("#texto").focus();
};
$("#fab").onclick = toggle;
$("#btnClose").onclick = toggle;
// Atalhos para a apresentação: index.html#chat abre o chat; #chat-trace também mostra as etapas
// (IA x regra) de cada resposta. Não há botão visível para isso: é só para a demonstração.
if (location.hash.startsWith("#chat")) toggle();
if (location.hash === "#chat-trace") document.body.classList.add("show-trace");

// Protocolo de atendimento (6 dígitos): gerado pelo servidor ao abrir a conversa e mostrado já na
// primeira mensagem. Todas as mensagens seguintes (e os chamados abertos) usam o mesmo número.
let protocolo = null;
async function iniciarConversa() {
  try {
    const res = await fetch("/api/conversas", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nome: $("#nome").value.trim() || null, telefone: $("#telefone").value.trim() || null }),
    });
    protocolo = (await res.json()).protocolo;
    $("#boasVindas").innerHTML =
      `Olá! 👋 Sou o assistente virtual da Dino Tech.\nSeu protocolo de atendimento é <b>${esc(protocolo)}</b>.\n` +
      `Como posso ajudar?<time>${hora()}</time>`;
  } catch {
    // servidor fora do ar: o protocolo será criado na primeira mensagem
  }
}
// Atendimento humano ao vivo: busca mensagens do atendente e avisos ("Atendente X entrou na conversa").
let ultimaMensagemAoVivo = 0;
async function buscarMensagensAoVivo() {
  if (!protocolo) return;
  try {
    const r = await (await fetch(`/api/conversas/${protocolo}/mensagens?depois=${ultimaMensagemAoVivo}`)).json();
    for (const m of r.mensagens) {
      ultimaMensagemAoVivo = Math.max(ultimaMensagemAoVivo, m.id);
      if (m.autor === "sistema") bolha(`👋 ${esc(m.texto)}`, "sys");
      else if (m.autor === "atendente")
        bolha(`<span class="autor">${esc(m.autor_nome || "Atendente")} · atendente</span>${esc(m.texto)}`, "in humano");
    }
    $("#statusTopo").innerHTML = r.atendente
      ? `<i class="dot"></i>Atendente ${esc(r.atendente)}`
      : `<i class="dot"></i>Assistente virtual`;
  } catch {}
}
setInterval(buscarMensagensAoVivo, 3000);

function novaConversa() {
  body.querySelectorAll(".msg:not(#boasVindas), .typing").forEach((el) => el.remove());
  protocolo = null;
  ultimaMensagemAoVivo = 0;
  iniciarConversa();
  $("#texto").focus();
}
$("#btnNovoCliente").onclick = novaConversa;
iniciarConversa();
