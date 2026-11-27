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
  const recentes = (await api("/api/conversas")).slice(0, 6);
  $("#recentes").innerHTML = recentes.length
    ? recentes.map((c) => `<tr onclick="location.href='historico.html#${esc(c.protocolo || "")}'">
        <td>${dataHora(c.ultima_atividade)}</td><td><b>${esc(c.protocolo || "—")}</b></td>
        <td>${esc(c.cliente_nome || "—")}</td>
        <td><div class="clip">${esc(c.ultima_mensagem)}</div>${qtdMensagens(c)}</td>
        <td><span class="chip ${c.urgencia}">${rot(c.urgencia)}</span></td>
        <td><span class="chip st-${c.status}">${rot(c.status)}</span></td></tr>`).join("")
    : '<tr><td colspan="6" class="empty">Nenhuma conversa ainda.</td></tr>';
}
const qtdMensagens = (c) =>
  `<small style="color:var(--muted)">${c.qtd_mensagens} mensage${c.qtd_mensagens === 1 ? "m" : "ns"} na conversa</small>`;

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
    ${t.protocolo ? `<a class="ver-conversa" href="historico.html#${esc(t.protocolo)}">Ver conversa completa →</a>` : ""}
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

// ------------------------------------------------------------ histórico (uma linha por protocolo)
let historico = [];
async function carregarHistorico() {
  historico = await api("/api/conversas");
  renderHistorico();
  const alvo = decodeURIComponent(location.hash.slice(1));  // historico.html#123456 abre a conversa
  if (alvo && historico.some((c) => c.protocolo === alvo)) abrirConversa(alvo);
}
function renderHistorico() {
  const q = $("#busca").value.toLowerCase();
  const cat = $("#fCategoria").value;
  const st = $("#fStatus").value;
  const texto = (c) => [c.protocolo, c.cliente_nome, c.cliente_telefone,
    ...c.mensagens.flatMap((m) => [m.mensagem, m.resposta])].join(" ").toLowerCase();
  const lista = historico.filter(
    (c) => (!cat || c.mensagens.some((m) => m.categoria === cat)) && (!st || c.status === st) &&
      (!q || texto(c).includes(q))
  );
  $("#contagem").textContent = `${lista.length} de ${historico.length} conversas`;
  $("#tabela").innerHTML = lista.length
    ? lista.map((c) => `<tr onclick="abrirConversa('${esc(c.protocolo || "")}')">
        <td><b>${esc(c.protocolo || "—")}</b></td><td>${dataHora(c.ultima_atividade)}</td>
        <td>${esc(c.cliente_nome || "—")}<br><small style="color:var(--muted)">${esc(c.cliente_telefone || "")}</small></td>
        <td><div class="clip">${esc(c.ultima_mensagem)}</div>${qtdMensagens(c)}</td>
        <td>${rot(c.categoria)}</td>
        <td><span class="chip ${c.urgencia}">${rot(c.urgencia)}</span></td>
        <td><span class="chip st-${c.status}">${rot(c.status)}</span></td></tr>`).join("")
    : '<tr><td colspan="7" class="empty">Nenhuma conversa encontrada.</td></tr>';
}
function abrirConversa(protocolo) {
  const c = historico.find((x) => x.protocolo === protocolo);
  if (!c) return;
  const hora = (iso) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  // sem quebras de linha dentro dos balões (o .msg usa white-space: pre-wrap)
  const transcricao = c.mensagens.map((m) =>
    `<div class="msg out">${esc(m.mensagem)}<time>${hora(m.criado_em)}</time></div>` +
    `<div class="msg in">${esc(m.resposta || "—")}<div class="meta">` +
    `<span class="chip">${rot(m.categoria)}</span><span class="chip ${m.urgencia}">${rot(m.urgencia)}</span>` +
    `<span class="chip st-${m.status}">${rot(m.status)}</span>` +
    (m.fontes.length ? `<span class="chip">FAQ ${esc(m.fontes.join(", "))}</span>` : "") +
    `<span class="chip">${esc(m.motor)}</span></div><time>${hora(m.criado_em)}</time></div>`).join("");
  const chamados = c.tickets.length
    ? c.tickets.map((t) => `<li><span class="chip ${t.prioridade}">${rot(t.prioridade)}</span>
        ${t.tipo === "oportunidade" ? "💼 Oportunidade" : "Chamado"} → <b>${rot(t.setor)}</b> · ${esc(t.motivo)}
        · <span class="chip st-${t.status === "resolvido" ? "resolvido_humano" : "transbordo_humano"}">${rot(t.status)}</span>
        ${t.resposta_humana ? `<br><small><b>Atendente:</b> ${esc(t.resposta_humana)}</small>` : ""}</li>`).join("")
    : "<li>Nenhum — resolvida pelo assistente.</li>";
  $("#detalhe").innerHTML = `
    <dt>Protocolo</dt><dd><b>${esc(c.protocolo || "—")}</b> · ${esc(c.canal)}</dd>
    <dt>Cliente</dt><dd>${esc(c.cliente_nome || "—")} · ${esc(c.cliente_telefone || "—")}</dd>
    <dt>Período</dt><dd>${dataHora(c.inicio)} → ${dataHora(c.ultima_atividade)} · ${c.qtd_mensagens} mensagens</dd>
    <dt>Situação</dt><dd><span class="chip st-${c.status}">${rot(c.status)}</span>
      <span class="chip ${c.urgencia}">urgência ${rot(c.urgencia)}</span></dd>
    <dt>Chamados</dt><dd><ul class="lista-chamados">${chamados}</ul></dd>`;
  $("#transcricao").innerHTML = transcricao;
  $("#modal").classList.add("open");
  $("#transcricao").scrollTop = $("#transcricao").scrollHeight;
}
async function exportarCSV() {
  const mensagens = await api("/api/atendimentos");  // CSV detalhado: uma linha por mensagem, com o protocolo
  const cols = ["protocolo", "id", "criado_em", "canal", "cliente_nome", "cliente_telefone", "mensagem", "categoria", "urgencia", "sentimento", "status", "motivo_transbordo", "resposta"];
  const csv = [cols.join(";"), ...mensagens.map((a) => cols.map((c) => `"${String(a[c] ?? "").replace(/"/g, '""')}"`).join(";"))].join("\n");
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
