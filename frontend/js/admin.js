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
  cancelamento_reembolso: "Cancelamento/reembolso", fora_escopo: "Fora de escopo", ambigua: "Ambígua/incompleta", elogio: "Elogio",
  respondido_ia: "Respondido pela IA", transbordo_humano: "Aguardando humano", resolvido_humano: "Resolvido por humano",
  aguardando_cliente: "Aguardando cliente", critica: "Crítica", alta: "Alta", media: "Média", baixa: "Baixa",
  aberto: "Aberto", em_atendimento: "Em atendimento", resolvido: "Resolvido",
  nao_resolvido: "Não resolvido", em_atendimento_humano: "Com atendente", com_atendente: "Com atendente",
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
  conversasPainel = await api("/api/conversas");
  const recentes = conversasPainel.slice(0, 6);
  $("#recentes").innerHTML = recentes.length
    ? recentes.map((c) => `<tr onclick="abrirConversa('${esc(c.protocolo || "")}')" title="Ver a conversa completa">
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
  // guarda a rolagem das conversas ao vivo para não "pular" a cada atualização
  const rolagem = {};
  document.querySelectorAll(".ao-vivo .msgs").forEach((el) => (rolagem[el.dataset.id] = el.scrollTop));
  $("#lista").innerHTML = lista.length
    ? lista.map(cardTicket).join("")
    : '<div class="card empty">🎉 Nenhum chamado nesta fila.</div>';
  document.querySelectorAll(".ao-vivo .msgs").forEach((el) => {
    el.scrollTop = el.dataset.id in rolagem ? rolagem[el.dataset.id] : el.scrollHeight;
  });
}

// Seções que o atendente abriu ("Resumo do caso", "Trecho do FAQ") continuam abertas mesmo com a atualização
// automática da fila; só fecham quando ele clicar de novo.
const detalhesAbertos = new Set();
const abrirTodosResumos = location.hash === "#abrir-resumos"; // tickets.html#abrir-resumos já abre todos
document.addEventListener("toggle", (e) => {
  const k = e.target?.dataset?.k;
  if (!k) return;
  if (e.target.open) { detalhesAbertos.add(k); detalhesFechados.delete(k); }
  else { detalhesAbertos.delete(k); detalhesFechados.add(k); }
}, true);
const detalhesFechados = new Set(); // fechados de propósito (respeitado mesmo com #abrir-resumos)

// Resumo do chamado em campos legíveis (o texto vem do servidor como "Campo: valor" por linha)
function resumoFormatado(texto) {
  const campos = [], conversa = [], novas = [];
  const rotulo = { categoria: "Categoria", prioridade: "Prioridade", urgência: "Prioridade", sentimento: "Sentimento" };
  for (const linha of String(texto || "").split("\n")) {
    const nova = linha.match(/^Nova mensagem \((\d{1,2}:\d{2})\):\s*(.*)$/);
    if (nova) { novas.push(`${nova[1]} · ${nova[2]}`); continue; }
    const m = linha.match(/^([^:]+):\s*(.*)$/);
    if (!m) continue;
    const [, chave, valor] = m;
    if (chave === "Conversa até aqui") { conversa.push(...valor.split(" | ")); continue; }
    if (chave === "Protocolo") continue; // já aparece no título do cartão
    if (valor.includes(" | ")) {  // "Categoria: x | Prioridade: y | Sentimento: z"
      for (const parte of `${chave}: ${valor}`.split(" | ")) {
        const [k, ...v] = parte.split(":");
        campos.push([rotulo[k.trim().toLowerCase()] || k.trim(), rot(v.join(":").trim())]);
      }
      continue;
    }
    const nomes = { "Pedido": "Pedido do cliente", "Destino": "Encaminhado para", "Motivo": "Motivo",
      "Por que foi encaminhado": "Sinais detectados", "Dados faltantes": "Falta saber" };
    campos.push([nomes[chave] || chave, chave === "Destino" ? rot(valor.split(" ")[0]) + " " + valor.split(" ").slice(1).join(" ") : valor]);
  }
  const lista = (itens) => `<ul>${itens.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>`;
  return `<dl class="resumo">${campos.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}` +
    (conversa.length ? `<dt>Antes do encaminhamento</dt><dd>${lista(conversa)}</dd>` : "") +
    (novas.length ? `<dt>Mensagens depois</dt><dd>${lista(novas)}</dd>` : "") + `</dl>`;
}

// nome do atendente (fica salvo neste navegador)
const nomeAtendente = () => (localStorage.getItem("atendente") || "").trim();
function salvarNomeAtendente(v) {
  try { localStorage.setItem("atendente", v.trim()); } catch {}
}

function conversaAoVivo(t) {
  const hora = (iso) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  const msgs = (t.mensagens_ao_vivo || []).map((m) =>
    m.autor === "sistema"
      ? `<div class="msg sys">${esc(m.texto)}</div>`
      : `<div class="msg ${m.autor}">${m.autor === "atendente" ? "" : `<span class="autor">${esc(m.autor_nome || t.cliente_nome || "Cliente")}</span>`}${esc(m.texto)}<time>${hora(m.criado_em)}</time></div>`
  ).join("");
  const ativo = t.status === "em_atendimento";
  return `<div class="ao-vivo">
      <div class="titulo">💬 Conversa ao vivo com o cliente${ativo ? ` · atendido por <b>${esc(t.responsavel)}</b>` : ""}</div>
      <div class="msgs" data-id="${t.id}">${msgs || `<div class="vazio">${ativo
        ? "Nenhuma mensagem ainda. Escreva para o cliente abaixo."
        : "Assuma o atendimento para conversar com o cliente."}</div>`}</div>
      ${ativo ? `<div class="enviar">
          <textarea placeholder="Escreva para o cliente… (Enter envia, Shift+Enter quebra linha)"
            onkeydown="if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();enviarAoCliente(${t.id})}"></textarea>
          <button class="btn primary" onclick="enviarAoCliente(${t.id})">Enviar</button>
        </div>` : ""}
    </div>`;
}

function cardTicket(t) {
  const done = t.status === "resolvido";
  const ativo = t.status === "em_atendimento";
  const chipStatus = done ? "resolvido_humano" : ativo ? "em_atendimento_humano" : "transbordo_humano";
  return `<article class="card ticket p-${t.prioridade} ${done ? "done" : ""}" data-id="${t.id}">
    <div class="ticket-top">
      <b>Protocolo ${esc(t.protocolo || "—")} · ${esc(t.cliente_nome || "Cliente")}</b>
      <span class="chip ${t.prioridade}">${rot(t.prioridade)}</span>
      ${t.tipo === "oportunidade" ? '<span class="chip oport">💼 Oportunidade comercial</span>' : ""}
      <span class="chip setor">→ ${rot(t.setor)}</span>
      <span class="chip">${esc(t.motivo)}</span>
      <span class="chip st-${chipStatus}">${rot(t.status)}${t.responsavel ? " · " + esc(t.responsavel) : ""}</span>
      <span class="when">${dataHora(t.criado_em)}</span>
    </div>
    <blockquote>“${esc(t.mensagem)}”</blockquote>
    <details data-k="${t.id}-resumo" ${detalhesAbertos.has(`${t.id}-resumo`) || (abrirTodosResumos && !detalhesFechados.has(`${t.id}-resumo`)) ? "open" : ""}>
      <summary>Resumo do caso</summary>${resumoFormatado(t.resumo)}</details>
    ${t.resposta_sugerida ? `<details data-k="${t.id}-faq" ${detalhesAbertos.has(`${t.id}-faq`) ? "open" : ""}>
      <summary>Trecho do FAQ relacionado (apoio ao atendente)</summary><p class="trecho-faq">${esc(t.resposta_sugerida)}</p></details>` : ""}
    ${t.protocolo ? `<a class="ver-conversa" href="historico.html#${esc(t.protocolo)}">Ver conversa completa →</a>` : ""}
    ${t.protocolo && (ativo || (t.mensagens_ao_vivo || []).length) ? conversaAoVivo(t) : ""}
    ${t.resposta_humana ? `<div class="human"><b>Observação do atendente:</b> ${esc(t.resposta_humana)}</div>` : ""}
    <div class="actions">
      ${!done && !ativo ? `<button class="btn primary" onclick="assumir(${t.id})">🙋 Assumir atendimento</button>` : ""}
      ${ativo ? `<button class="btn success" onclick="encerrar(${t.id}, 'resolvido')">✓ Resolvido</button>
                 <button class="btn danger" onclick="encerrar(${t.id}, 'nao_resolvido')">✗ Não resolvido</button>` : ""}
    </div>
  </article>`;
}

async function assumir(id) {
  let nome = nomeAtendente();
  if (!nome) {
    nome = (prompt("Qual é o seu nome? (o cliente vai ver: \"Atendente <nome> entrou na conversa\")") || "").trim();
    if (!nome) return;
    salvarNomeAtendente(nome);
    $("#nomeAtendente") && ($("#nomeAtendente").value = nome);
  }
  await api(`/api/tickets/${id}`, { method: "PATCH", body: JSON.stringify({ status: "em_atendimento", responsavel: nome }) });
  toast(`Você assumiu o atendimento. O cliente foi avisado.`);
  await carregarTickets();
  document.querySelector(`.ticket[data-id="${id}"] .enviar textarea`)?.focus();
  atualizarBadge();
}

async function enviarAoCliente(id) {
  const campo = document.querySelector(`.ticket[data-id="${id}"] .enviar textarea`);
  const texto = campo?.value.trim();
  if (!texto) return;
  await api(`/api/tickets/${id}/mensagens`, { method: "POST", body: JSON.stringify({ texto, atendente: nomeAtendente() || "Atendente" }) });
  campo.value = "";
  campo.blur();
  await carregarTickets();
  document.querySelector(`.ticket[data-id="${id}"] .enviar textarea`)?.focus();
}

async function encerrar(id, resultado) {
  const rotulo = resultado === "resolvido" ? "resolvido" : "NÃO resolvido";
  const observacao = prompt(`Encerrar como ${rotulo}. Observação para o registro (opcional):`, "");
  if (observacao === null) return; // cancelou
  await api(`/api/tickets/${id}/encerrar`, {
    method: "POST",
    body: JSON.stringify({ resultado, atendente: nomeAtendente() || "Atendente", observacao: observacao.trim() || null }),
  });
  toast(resultado === "resolvido" ? "Atendimento encerrado como resolvido" : "Atendimento encerrado como não resolvido");
  carregarTickets();
  atualizarBadge();
}

// ------------------------------------------------------------ histórico (uma linha por protocolo)
let historico = [];
let conversasPainel = []; // conversas carregadas no painel (abrem na mesma página)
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
  const c = [...historico, ...conversasPainel].find((x) => x.protocolo === protocolo);
  if (!c) return;
  const hora = (iso) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  // fase com o assistente (pergunta + resposta) e fase ao vivo com o atendente, em ordem de horário.
  // Sem quebras de linha dentro dos balões (o .msg usa white-space: pre-wrap).
  const doAssistente = c.mensagens.map((m) => ({
    quando: m.criado_em, ordem: 0,
    html: `<div class="msg out">${esc(m.mensagem)}<time>${hora(m.criado_em)}</time></div>` +
      `<div class="msg in">${esc(m.resposta || "—")}<div class="meta">` +
      `<span class="chip">${rot(m.categoria)}</span><span class="chip ${m.urgencia}">${rot(m.urgencia)}</span>` +
      `<span class="chip st-${m.status}">${rot(m.status)}</span>` +
      (m.fontes.length ? `<span class="chip">FAQ ${esc(m.fontes.join(", "))}</span>` : "") +
      `<span class="chip">${esc(m.motor)}</span></div><time>${hora(m.criado_em)}</time></div>`,
  }));
  const aoVivo = (c.mensagens_ao_vivo || []).map((m) => ({
    quando: m.criado_em, ordem: 1,
    html: m.autor === "sistema" ? `<div class="msg sys">${esc(m.texto)}</div>`
      : m.autor === "atendente"
        ? `<div class="msg in humano"><span class="autor">${esc(m.autor_nome || "Atendente")} · atendente</span>${esc(m.texto)}<time>${hora(m.criado_em)}</time></div>`
        : `<div class="msg out">${esc(m.texto)}<time>${hora(m.criado_em)}</time></div>`,
  }));
  const transcricao = [...doAssistente, ...aoVivo]
    .sort((a, b) => a.quando.localeCompare(b.quando) || a.ordem - b.ordem)
    .map((x) => x.html).join("");
  const stChamado = (s) => (s === "resolvido" ? "resolvido_humano" : s === "em_atendimento" ? "em_atendimento_humano"
    : s === "nao_resolvido" ? "nao_resolvido" : "transbordo_humano");
  const chamados = c.tickets.length
    ? c.tickets.map((t) =>
        `<li class="chamado-item"><div class="linha">` +
        `<span class="chip ${t.prioridade}">${rot(t.prioridade)}</span>` +
        `<span class="chip setor">${t.tipo === "oportunidade" ? "💼 Oportunidade" : "Chamado"} → ${rot(t.setor)}</span>` +
        `<span class="chip st-${stChamado(t.status)}">${rot(t.status)}${t.responsavel ? " · " + esc(t.responsavel) : ""}</span>` +
        `</div><div class="motivo">${esc(t.motivo)}</div>` +
        (t.resposta_humana ? `<div class="obs"><b>Observação:</b> ${esc(t.resposta_humana)}</div>` : "") +
        `</li>`).join("")
    : `<li class="chamado-item vazio">Nenhum: resolvida pelo assistente.</li>`;
  $("#detalhe").innerHTML =
    `<dt>Protocolo</dt><dd><b>${esc(c.protocolo || "—")}</b> · ${esc(c.canal)}</dd>` +
    `<dt>Cliente</dt><dd>${esc(c.cliente_nome || "—")}${c.cliente_telefone ? " · " + esc(c.cliente_telefone) : ""}</dd>` +
    `<dt>Período</dt><dd>${dataHora(c.inicio)} → ${dataHora(c.ultima_atividade)} · ${c.qtd_mensagens} mensagens</dd>` +
    `<dt>Situação</dt><dd class="chips"><span class="chip st-${c.status}">${rot(c.status)}</span>` +
    `<span class="chip ${c.urgencia}">urgência ${rot(c.urgencia)}</span></dd>` +
    `<dt>Chamados</dt><dd><ul class="lista-chamados">${chamados}</ul></dd>`;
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
setInterval(() => { if (document.body.dataset.page !== "historico") ciclo(); atualizarBadge(); }, 3000);
