// Código compartilhado pelas telas administrativas + lógica de cada página.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const api = async (url, opts = {}) => {
  const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) throw new Error(`${r.status}`);
  return r.json();
};
const dataHora = (iso) => new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const toast = (msg) => {
  const t = document.createElement("div");
  t.className = "toast";
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 2200);
};

const ROTULOS = {
  duvida_comercial: "Dúvida comercial", suporte_tecnico: "Suporte técnico", reclamacao: "Reclamação",
  cancelamento_reembolso: "Cancelamento/reembolso", fora_escopo: "Fora de escopo", ambigua: "Ambígua/incompleta",
  respondido_ia: "Respondido pela IA", transbordo_humano: "Aguardando humano", resolvido_humano: "Resolvido por humano",
  aguardando_cliente: "Aguardando cliente", critica: "Crítica", alta: "Alta", media: "Média", baixa: "Baixa",
  aberto: "Aberto", em_atendimento: "Em atendimento", resolvido: "Resolvido",
  positivo: "Positivo", neutro: "Neutro", negativo: "Negativo", muito_negativo: "Muito negativo",
  encaminhado_comercial: "Encaminhado ao comercial",
  comercial: "Comercial", financeiro: "Financeiro", suporte: "Suporte técnico", atendimento: "Atendimento",
  chamado: "Chamado", oportunidade: "Oportunidade comercial",
};
const rot = (k) => ROTULOS[k] || k;

// ------------------------------------------------------------ sidebar
const ICONES = {
  dashboard: '<path d="M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z"/>',
  tickets: '<path d="M4 4h16v16H4z"/><path d="M8 9h8M8 13h8M8 17h5"/>',
  historico: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  site: '<path d="M21 11.5a8.4 8.4 0 0 1-12.6 7.3L3 21l2.2-5.4A8.5 8.5 0 1 1 21 11.5z"/>',
};
function montarSidebar() {
  const pagina = document.body.dataset.page;
  const link = (id, href, txt, extra = "") =>
    `<a class="nav ${pagina === id ? "active" : ""}" href="${href}"><svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">${ICONES[id]}</svg>${txt}${extra}</a>`;
  $("#sidebar").innerHTML = `
    <a class="brand" href="index.html"><img class="brand-logo" src="img/logo.png" alt="Dino Tech" />Dino Tech</a>
    ${link("dashboard", "dashboard.html", "Painel")}
    ${link("tickets", "tickets.html", "Fila de chamados", '<span class="badge-count" id="badge" hidden></span>')}
    ${link("historico", "historico.html", "Histórico")}
    ${link("site", "index.html", "Site e conversa")}
    <div class="foot" id="motorIA">…</div>`;
  api("/api/status").then((s) => ($("#motorIA").innerHTML = `Motor de IA:<br><b>${esc(s.motor_ia)}</b>`)).catch(() => {});
  atualizarBadge();
}
async function atualizarBadge() {
  try {
    const m = await api("/api/metricas");
    const b = $("#badge");
    b.hidden = !m.tickets_abertos;
    b.textContent = m.tickets_abertos;
  } catch {}
}

// ------------------------------------------------------------ dashboard
function barras(alvo, dados, ordem) {
  const chaves = (ordem || Object.keys(dados).sort((a, b) => dados[b] - dados[a])).filter((k) => dados[k]);
  if (!chaves.length) return ($(alvo).innerHTML = '<div class="empty">Sem dados ainda — envie mensagens pelo chat.</div>');
  const max = Math.max(...chaves.map((k) => dados[k]));
  const total = chaves.reduce((s, k) => s + dados[k], 0);
  $(alvo).innerHTML = chaves
    .map((k) => `<div class="bar-row" title="${esc(rot(k))}: ${dados[k]} (${Math.round((100 * dados[k]) / total)}%)">
        <span>${esc(rot(k))}</span>
        <div class="bar-track"><div class="bar-fill" style="width:${(100 * dados[k]) / max}%"></div></div>
        <span class="n">${dados[k]}</span></div>`)
    .join("");
}
async function carregarDashboard() {
  const m = await api("/api/metricas");
  $("#kTotal").textContent = m.total;
  $("#kAuto").textContent = `${m.taxa_automacao}%`;
  $("#kAutoSub").textContent = `${m.automaticos} sem intervenção humana`;
  $("#kTrans").textContent = m.transbordos;
  $("#kOport").textContent = m.oportunidades;
  $("#kAbertos").textContent = m.tickets_abertos;
  $("#kTempo").textContent = m.tempo_medio_ms >= 1000 ? `${(m.tempo_medio_ms / 1000).toFixed(1)} s` : `${m.tempo_medio_ms} ms`;
  barras("#gCategoria", m.por_categoria);
  barras("#gUrgencia", m.por_urgencia, ["critica", "alta", "media", "baixa"]);
  barras("#gStatus", m.por_status);
  barras("#gMotivo", m.por_motivo);
  barras("#gSetor", m.por_setor);
  const recentes = (await api("/api/atendimentos")).slice(0, 6);
  $("#recentes").innerHTML = recentes.length
    ? recentes.map((a) => `<tr onclick="location.href='historico.html'"><td>${dataHora(a.criado_em)}</td><td>${esc(a.cliente_nome || "—")}</td>
        <td><div class="clip">${esc(a.mensagem)}</div></td><td><span class="chip ${a.urgencia}">${rot(a.urgencia)}</span></td>
        <td><span class="chip st-${a.status}">${rot(a.status)}</span></td></tr>`).join("")
    : '<tr><td colspan="5" class="empty">Nenhum atendimento ainda.</td></tr>';
}

// ------------------------------------------------------------ tickets
let filtroTicket = "pendentes";
let filtroSetor = "";
async function carregarTickets() {
  let lista = await api("/api/tickets");
  if (filtroTicket === "pendentes") lista = lista.filter((t) => t.status !== "resolvido");
  else if (filtroTicket !== "todos") lista = lista.filter((t) => t.status === filtroTicket);
  if (filtroSetor === "oportunidade") lista = lista.filter((t) => t.tipo === "oportunidade");
  else if (filtroSetor) lista = lista.filter((t) => t.setor === filtroSetor);
  const abertos = document.activeElement?.closest?.(".ticket"); // não redesenha enquanto o atendente digita
  if (abertos && document.activeElement.tagName === "TEXTAREA") return;
  $("#lista").innerHTML = lista.length
    ? lista.map(cardTicket).join("")
    : '<div class="card empty">🎉 Nenhum chamado nesta fila.</div>';
}
function cardTicket(t) {
  const done = t.status === "resolvido";
  return `<article class="card ticket p-${t.prioridade} ${done ? "done" : ""}" data-id="${t.id}">
    <div class="ticket-top">
      <b>Protocolo ${esc(t.protocolo || "—")} · ${esc(t.cliente_nome || "Cliente")}</b>
      <span class="chip ${t.prioridade}">${rot(t.prioridade)}</span>
      ${t.tipo === "oportunidade" ? '<span class="chip oport">💼 Oportunidade comercial</span>' : ""}
      <span class="chip setor">→ ${rot(t.setor)}</span>
      <span class="chip">${esc(t.motivo)}</span>
      <span class="chip st-${done ? "resolvido_humano" : "transbordo_humano"}">${rot(t.status)}${t.responsavel ? " · " + esc(t.responsavel) : ""}</span>
      <span class="when">${dataHora(t.criado_em)}</span>
    </div>
    <blockquote>“${esc(t.mensagem)}”</blockquote>
    <pre>${esc(t.resumo)}</pre>
    ${t.resposta_sugerida ? `<details><summary>Trecho da base de conhecimento relacionado (apoio ao atendente)</summary><p>${esc(t.resposta_sugerida)}</p></details>` : ""}
    ${t.resposta_humana ? `<div class="human"><b>Resposta do atendente:</b> ${esc(t.resposta_humana)}</div>` : ""}
    ${done ? "" : `
      <textarea placeholder="Escreva a resposta para o cliente…"></textarea>
      <div class="actions">
        ${t.status === "aberto" ? `<button class="btn" onclick="mudarTicket(${t.id}, 'em_atendimento')">🙋 Assumir</button>` : ""}
        <button class="btn success" onclick="mudarTicket(${t.id}, 'resolvido')">✓ Responder e resolver</button>
      </div>`}
  </article>`;
}
async function mudarTicket(id, status) {
  const card = document.querySelector(`.ticket[data-id="${id}"]`);
  const resposta = card.querySelector("textarea")?.value.trim() || null;
  if (status === "resolvido" && !resposta) return toast("Escreva a resposta antes de resolver.");
  const responsavel = localStorage.getItem("atendente") || "Atendente";
  await api(`/api/tickets/${id}`, { method: "PATCH", body: JSON.stringify({ status, responsavel, resposta_humana: resposta }) });
  card.querySelector("textarea") && (card.querySelector("textarea").value = "");
  document.activeElement?.blur();
  toast(status === "resolvido" ? `Chamado #${id} resolvido` : `Chamado #${id} assumido`);
  carregarTickets();
  atualizarBadge();
}

// ------------------------------------------------------------ histórico
let historico = [];
async function carregarHistorico() {
  historico = await api("/api/atendimentos");
  renderHistorico();
}
function renderHistorico() {
  const q = $("#busca").value.toLowerCase();
  const cat = $("#fCategoria").value;
  const st = $("#fStatus").value;
  const lista = historico.filter(
    (a) => (!cat || a.categoria === cat) && (!st || a.status === st) &&
      (!q || `${a.mensagem} ${a.cliente_nome} ${a.resposta} ${a.protocolo}`.toLowerCase().includes(q))
  );
  $("#contagem").textContent = `${lista.length} de ${historico.length} atendimentos`;
  $("#tabela").innerHTML = lista.length
    ? lista.map((a) => `<tr onclick="abrirDetalhe(${a.id})">
        <td>${esc(a.protocolo || "—")}</td><td>${dataHora(a.criado_em)}</td>
        <td>${esc(a.cliente_nome || "—")}<br><small style="color:var(--muted)">${esc(a.cliente_telefone || "")}</small></td>
        <td><div class="clip">${esc(a.mensagem)}</div></td>
        <td>${rot(a.categoria)}</td>
        <td><span class="chip ${a.urgencia}">${rot(a.urgencia)}</span></td>
        <td><span class="chip st-${a.status}">${rot(a.status)}</span></td></tr>`).join("")
    : '<tr><td colspan="7" class="empty">Nenhum atendimento encontrado.</td></tr>';
}
function abrirDetalhe(id) {
  const a = historico.find((x) => x.id === id);
  $("#detalhe").innerHTML = `
    <dt>Protocolo</dt><dd>${esc(a.protocolo || "—")} · ${dataHora(a.criado_em)} · ${esc(a.canal)}</dd>
    <dt>Cliente</dt><dd>${esc(a.cliente_nome || "—")} · ${esc(a.cliente_telefone || "—")}</dd>
    <dt>Mensagem</dt><dd>${esc(a.mensagem)}</dd>
    <dt>Categoria</dt><dd>${rot(a.categoria)}</dd>
    <dt>Urgência</dt><dd><span class="chip ${a.urgencia}">${rot(a.urgencia)}</span></dd>
    <dt>Sentimento</dt><dd>${rot(a.sentimento)}</dd>
    <dt>Situação</dt><dd><span class="chip st-${a.status}">${rot(a.status)}</span></dd>
    ${a.motivo_transbordo ? `<dt>Motivo transbordo</dt><dd>${esc(a.motivo_transbordo)}</dd>` : ""}
    <dt>Resposta</dt><dd>${esc(a.resposta || "—")}</dd>
    <dt>Fontes (base)</dt><dd>${a.fontes.length ? a.fontes.join(", ") : "—"}</dd>
    <dt>Motor / tempo</dt><dd>${esc(a.motor)} · ${a.tempo_ms} ms</dd>`;
  $("#modal").classList.add("open");
}
function exportarCSV() {
  const cols = ["protocolo", "id", "criado_em", "canal", "cliente_nome", "cliente_telefone", "mensagem", "categoria", "urgencia", "sentimento", "status", "motivo_transbordo", "resposta"];
  const csv = [cols.join(";"), ...historico.map((a) => cols.map((c) => `"${String(a[c] ?? "").replace(/"/g, '""')}"`).join(";"))].join("\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" }));
  link.download = "atendimentos.csv";
  link.click();
}

// ------------------------------------------------------------ init
montarSidebar();
const PAGINAS = { dashboard: carregarDashboard, tickets: carregarTickets, historico: carregarHistorico };
const carregar = PAGINAS[document.body.dataset.page];
const ciclo = () => carregar().catch(() => toast("Servidor fora do ar. Rode: uvicorn backend.main:app"));
ciclo();
setInterval(() => { if (document.body.dataset.page !== "historico") ciclo(); atualizarBadge(); }, 5000);
