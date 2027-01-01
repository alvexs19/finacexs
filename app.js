const currency = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const compactCurrency = new Intl.NumberFormat("pt-BR", {
  style: "currency", currency: "BRL", notation: "compact", maximumFractionDigits: 1,
});
const chartColors = ["#63d6a2", "#ff8291", "#a78bfa", "#f4c578", "#76cbe5", "#e58dc5", "#91a7ff", "#a7cf72", "#d8a77a"];
const $ = (selector) => document.querySelector(selector);
const typeNames = { entrada: "Entrada", despesa: "Despesa", investimento: "Investimento" };
const groups = [
  { type: "entrada", title: "Entradas", total: "Recebido" },
  { type: "despesa", title: "Despesas", total: "Gasto" },
  { type: "investimento", title: "Investimentos", total: "Movimentado" },
];
let transactions = [];
let currentDashboard = null;
let searchTimer = null;

function showError(message) {
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.setAttribute("role", "alert");
  toast.textContent = message;
  document.body.append(toast);
  window.setTimeout(() => toast.remove(), 4000);
}

async function request(path, options = {}) {
  const response = await fetch(path, options);
  let payload;
  try {
    payload = await response.json();
  } catch {
    if (!response.ok) throw new Error("Não foi possível concluir a operação.");
    return null;
  }
  if (!response.ok) throw new Error(payload.error || "Não foi possível concluir a operação.");
  return payload;
}

function formatCompactMoney(amount) {
  return compactCurrency.format(amount || 0);
}

function getFilters() {
  return {
    month: $("#month-picker").value,
    type: $("#type-filter").value,
    classification: $("#classification-filter").value,
    search: $("#search-filter").value.trim(),
  };
}

function filterQuery() {
  const params = new URLSearchParams();
  Object.entries(getFilters()).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  return params.toString();
}

async function refresh() {
  const query = filterQuery();
  $("#export-csv").href = `/api/export.csv${query ? `?${query}` : ""}`;
  try {
    const [list, dashboard] = await Promise.all([
      request(`/api/transactions${query ? `?${query}` : ""}`),
      request(`/api/dashboard?month=${encodeURIComponent($("#month-picker").value)}`),
    ]);
    transactions = list.transactions;
    currentDashboard = dashboard;
    renderSummary();
    renderTransactions();
    renderCharts();
  } catch (error) {
    showError(error.message);
  }
}

function renderSummary() {
  const totals = currentDashboard.totals;
  const details = currentDashboard.details;
  $("#fixed-income").textContent = currency.format(details.fixed_income);
  $("#total-income").textContent = currency.format(totals.entradas);
  $("#fixed-expenses").textContent = currency.format(details.fixed_expenses);
  $("#variable-expenses").textContent = currency.format(details.variable_expenses);
  $("#total-expenses").textContent = currency.format(totals.despesas);
  $("#variable-bonus").textContent = currency.format(details.variable_and_bonus_income);
  $("#variable-detail").textContent =
    `${currency.format(details.variable_income)} variável · ${currency.format(details.bonus_income)} bônus`;
  $("#contributions").textContent = currency.format(totals.aportes);
  $("#all-contributions").textContent = currency.format(details.all_contributions);
  $("#earnings").textContent = currency.format(totals.rendimentos);
  $("#return-ratio").textContent = details.return_ratio === null
    ? "—"
    : `${details.return_ratio.toLocaleString("pt-BR", { maximumFractionDigits: 2 })}%`;
  const balance = $("#balance");
  balance.textContent = currency.format(totals.saldo);
  balance.classList.toggle("negative", totals.saldo < 0);

  const date = new Date(`${currentDashboard.month}-01T12:00:00`);
  $("#chart-month-label").textContent = date.toLocaleDateString("pt-BR", { month: "long", year: "numeric" });
}

function makeSvg(tag, attributes = {}) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  Object.entries(attributes).forEach(([key, value]) => element.setAttribute(key, value));
  return element;
}

function renderCharts() {
  drawDistribution();
  drawTrend();
}

function distributionLabel(value) {
  const labels = {
    fixa: "Fixa",
    variável: "Variável",
    bônus: "Bônus",
    aporte: "Aporte",
    rendimento: "Rendimento",
  };
  return labels[value] || value;
}

function drawDistribution() {
  const kind = $("#distribution-kind").value;
  const titles = {
    expenses_by_category: ["Despesas por categoria", "Ainda não há despesas neste mês. Cadastre uma para ver a distribuição."],
    income_by_classification: ["Entradas por origem", "Ainda não há entradas neste mês. Cadastre uma para ver a distribuição."],
    investments_by_movement: ["Investimentos por movimento", "Ainda não há movimentos de investimento neste mês."],
  };
  const [title, emptyText] = titles[kind];
  $("#breakdown-title").textContent = title;
  $("#breakdown-subtitle").textContent = `Distribuição no mês de ${$("#chart-month-label").textContent}`;
  const data = currentDashboard.distribution[kind] || {};
  const entries = Object.entries(data).filter(([, value]) => value > 0).sort((a, b) => b[1] - a[1]);
  const chart = $("#distribution-chart");
  const legend = $("#distribution-legend");
  chart.replaceChildren();
  legend.replaceChildren();
  $("#distribution-content").hidden = entries.length === 0;
  $("#distribution-empty").hidden = entries.length !== 0;
  $("#distribution-empty").textContent = emptyText;
  if (!entries.length) return;

  const svg = makeSvg("svg", {
    viewBox: "0 0 220 220", role: "img", "aria-label": title,
  });
  const total = entries.reduce((sum, [, value]) => sum + value, 0);
  const radius = 78;
  const circumference = 2 * Math.PI * radius;
  svg.append(makeSvg("circle", {
    cx: 110, cy: 110, r: radius, fill: "none", stroke: "#2b2937", "stroke-width": 25,
  }));
  let offset = 0;
  entries.forEach(([label, amount], index) => {
    const length = amount / total * circumference;
    svg.append(makeSvg("circle", {
      cx: 110, cy: 110, r: radius, fill: "none", stroke: chartColors[index % chartColors.length],
      "stroke-width": 25, "stroke-dasharray": `${length} ${circumference - length}`,
      "stroke-dashoffset": -offset, transform: "rotate(-90 110 110)",
    }));
    offset += length;

    const item = document.createElement("li");
    const swatch = document.createElement("i");
    swatch.style.backgroundColor = chartColors[index % chartColors.length];
    const name = document.createElement("span");
    name.className = "category-name";
    name.textContent = distributionLabel(label);
    const value = document.createElement("strong");
    value.textContent = currency.format(amount);
    item.append(swatch, name, value);
    legend.append(item);
  });
  const centerTotal = makeSvg("text", { x: 110, y: 106, "text-anchor": "middle", class: "donut-total" });
  centerTotal.textContent = formatCompactMoney(total);
  const centerLabel = makeSvg("text", { x: 110, y: 128, "text-anchor": "middle", class: "donut-caption" });
  centerLabel.textContent = "no mês";
  svg.append(centerTotal, centerLabel);
  chart.append(svg);
}

function drawTrend() {
  const host = $("#trend-chart");
  host.replaceChildren();
  const series = currentDashboard.six_months;
  const width = Math.max(360, host.clientWidth || 540);
  const height = 270;
  const margin = { top: 16, right: 12, bottom: 34, left: 48 };
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const maxValue = Math.max(0, ...series.flatMap((item) => [item.entradas, item.despesas, item.aportes]));
  if (maxValue === 0) {
    const empty = document.createElement("p");
    empty.className = "chart-empty";
    empty.textContent = "Ainda não há movimentações nesses meses. Seus dados aparecerão aqui.";
    host.append(empty);
    return;
  }
  const ceiling = maxValue * 1.15;
  const svg = makeSvg("svg", {
    viewBox: `0 0 ${width} ${height}`, role: "img",
    "aria-label": "Comparação mensal de entradas, despesas e aportes",
  });
  for (let index = 0; index <= 4; index += 1) {
    const y = margin.top + (plotHeight / 4) * index;
    const line = makeSvg("line", {
      x1: margin.left, x2: width - margin.right, y1: y, y2: y, class: "chart-gridline",
    });
    const tick = makeSvg("text", {
      x: margin.left - 7, y: y + 3, "text-anchor": "end", class: "axis-label",
    });
    tick.textContent = formatCompactMoney(ceiling * (1 - index / 4));
    svg.append(line, tick);
  }
  const seriesKeys = [
    { key: "entradas", color: "#63d6a2" },
    { key: "despesas", color: "#ff8291" },
    { key: "aportes", color: "#a78bfa" },
  ];
  const slotWidth = plotWidth / series.length;
  const barWidth = Math.min(20, slotWidth * .19);
  series.forEach((item, index) => {
    const center = margin.left + slotWidth * (index + .5);
    seriesKeys.forEach((entry, seriesIndex) => {
      const value = item[entry.key];
      const barHeight = (value / ceiling) * plotHeight;
      const bar = makeSvg("rect", {
        x: center + (seriesIndex - 1) * (barWidth + 3) - barWidth / 2,
        y: margin.top + plotHeight - barHeight,
        width: barWidth,
        height: value > 0 ? Math.max(2, barHeight) : 0,
        rx: 3,
        fill: entry.color,
      });
      const title = makeSvg("title");
      title.textContent = `${entry.key}: ${currency.format(value)}`;
      bar.append(title);
      svg.append(bar);
    });
    const date = new Date(`${item.month}-01T12:00:00`);
    const label = makeSvg("text", {
      x: center, y: height - 10, "text-anchor": "middle", class: "axis-label month-label",
    });
    label.textContent = `${date.toLocaleDateString("pt-BR", { month: "short" }).replace(".", "")}/${item.month.slice(2, 4)}`;
    svg.append(label);
  });
  host.append(svg);
}

function el(tag, className = "", text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function classificationText(item) {
  if (item.type === "investimento") return item.movement === "aporte" ? "Aporte" : "Rendimento";
  if (item.classification === "bônus") return "Bônus";
  return item.classification === "fixa" ? "Fixa" : "Variável";
}

function createTransactionRow(item) {
  const row = document.createElement("tr");
  const nameCell = document.createElement("td");
  const name = el("div", "transaction-name");
  const symbols = { entrada: "↗", despesa: "↘", investimento: "◈" };
  name.append(el("span", `transaction-symbol ${item.type}`, symbols[item.type]));
  const labels = el("div");
  labels.append(el("div", "description", item.description));
  const sub = item.type === "investimento"
    ? (item.movement === "aporte" ? "Aporte · principal" : "Rendimento manual")
    : item.type === "despesa"
      ? `Categoria · ${item.category || "Sem categoria"}`
      : (item.classification === "bônus" ? "Bônus" : "");
  if (sub) labels.append(el("div", "subdescription", sub));
  name.append(labels);
  nameCell.append(name);

  const typeCell = document.createElement("td");
  const typeBadge = el("span", `type-badge ${item.type}`, typeNames[item.type]);
  if (item.classification === "bônus") typeBadge.append(el("span", "bonus-badge", "✧ bônus"));
  if (item.type === "investimento") {
    typeBadge.textContent = `Investimento · ${item.movement === "aporte" ? "aporte" : "rendimento"}`;
  }
  typeCell.append(typeBadge);

  const classCell = document.createElement("td");
  const classification = el("span", "classification-badge", `● ${classificationText(item)}`);
  if (item.classification) classification.classList.add(item.classification);
  classCell.append(classification);
  const date = new Date(`${item.date}T12:00:00`).toLocaleDateString("pt-BR");
  const dateCell = el("td", "date-cell", date);
  const amountCell = el("td", `amount-cell ${item.type}`, currency.format(item.amount));
  const actionCell = document.createElement("td");
  const actions = el("div", "row-actions");
  const edit = el("button", "icon-button", "✎");
  edit.type = "button";
  edit.title = "Editar";
  edit.setAttribute("aria-label", `Editar ${item.description}`);
  edit.addEventListener("click", () => openDialog(item));
  const remove = el("button", "icon-button delete", "⌫");
  remove.type = "button";
  remove.title = "Excluir";
  remove.setAttribute("aria-label", `Excluir ${item.description}`);
  remove.addEventListener("click", () => deleteTransaction(item));
  actions.append(edit, remove);
  actionCell.append(actions);
  row.append(nameCell, typeCell, classCell, dateCell, amountCell, actionCell);
  return row;
}

function renderTransactions() {
  const list = $("#transaction-list");
  list.replaceChildren();
  const count = transactions.length;
  $("#transaction-count").textContent = `${count} ${count === 1 ? "registro" : "registros"}`;
  $("#empty-state").hidden = count !== 0;
  $("table").hidden = count === 0;
  if (!count) {
    const noMatches = $("#search-filter").value.trim() || $("#type-filter").value || $("#classification-filter").value;
    $("#empty-title").textContent = noMatches ? "Nenhum resultado por aqui." : "Tudo começa com um registro.";
    $("#empty-description").textContent = noMatches
      ? "Tente mudar os filtros ou a busca para encontrar sua transação."
      : "Adicione sua primeira transação para acompanhar seu dinheiro por aqui.";
    $("#empty-add").hidden = Boolean(noMatches);
    return;
  }
  $("#empty-add").hidden = true;
  const newestFirst = transactions.slice().sort((left, right) =>
    right.date.localeCompare(left.date) || right.id - left.id);
  groups.forEach((group) => {
    const items = newestFirst.filter((item) => item.type === group.type);
    if (!items.length) return;
    const total = items.reduce((sum, item) => sum + item.amount, 0);
    const header = document.createElement("tr");
    header.className = `transaction-group-row ${group.type}`;
    const cell = document.createElement("th");
    cell.colSpan = 6;
    cell.scope = "rowgroup";
    const heading = el("div", "transaction-group-heading");
    heading.append(
      el("span", "transaction-group-name", group.title),
      el("span", "transaction-group-total", `${group.total}: ${currency.format(total)}`),
    );
    cell.append(heading);
    header.append(cell);
    list.append(header);
    items.forEach((item) => list.append(createTransactionRow(item)));
  });
}

function selectedRadio(name) {
  return $(`input[name="${name}"]:checked`).value;
}

function setRadio(name, value) {
  const radio = $(`input[name="${name}"][value="${value}"]`);
  if (radio) radio.checked = true;
}

function updateFormFields() {
  const type = selectedRadio("transaction-type");
  const investment = type === "investimento";
  const expense = type === "despesa";
  $("#classification-field").hidden = investment;
  $("#category-field").hidden = !expense;
  $("#category-field").querySelector("input").required = expense;
  $("#bonus-field").hidden = type !== "entrada";
  $("#movement-field").hidden = !investment;
  if (investment) $("#form-bonus").checked = false;
  $("#save-transaction").textContent = `Salvar ${typeNames[type].toLocaleLowerCase("pt-BR")}`;
}

function localDate() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

function openDialog(item = null) {
  const form = $("#transaction-form");
  form.reset();
  $("#form-error").hidden = true;
  $("#form-error").textContent = "";
  $("#transaction-id").value = item ? item.id : "";
  $("#dialog-title").textContent = item ? "Editar transação" : "Nova transação";
  $("#form-description").value = item?.description || "";
  $("#form-amount").value = item ? item.amount.toFixed(2).replace(".", ",") : "";
  $("#form-date").value = item?.date || localDate();
  setRadio("transaction-type", item?.type || "entrada");
  setRadio("classification", item?.classification === "fixa" ? "fixa" : "variável");
  setRadio("movement", item?.movement || "aporte");
  $("#form-category").value = item?.category || "";
  $("#form-bonus").checked = item?.classification === "bônus";
  updateFormFields();
  $("#transaction-dialog").showModal();
  $("#form-description").focus();
}

function closeDialog() {
  $("#transaction-dialog").close();
}

function amountForApi(value) {
  const normalized = value.trim().replace(/\s/g, "").replace(/\.(?=\d{3}(?:\D|$))/g, "").replace(",", ".");
  return /^\d+(?:\.\d{1,2})?$/.test(normalized) ? normalized : null;
}

async function saveTransaction(event) {
  event.preventDefault();
  const type = selectedRadio("transaction-type");
  const amount = amountForApi($("#form-amount").value);
  const error = $("#form-error");
  if (!amount) {
    error.textContent = "Informe um valor válido, com até duas casas decimais.";
    error.hidden = false;
    return;
  }
  const data = {
    date: $("#form-date").value,
    type,
    description: $("#form-description").value,
    amount,
    classification: type === "investimento"
      ? null
      : type === "entrada" && $("#form-bonus").checked
        ? "bônus"
        : selectedRadio("classification"),
    category: type === "despesa" ? $("#form-category").value : null,
    movement: type === "investimento" ? selectedRadio("movement") : null,
  };
  const id = $("#transaction-id").value;
  try {
    await request(id ? `/api/transactions/${id}` : "/api/transactions", {
      method: id ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    closeDialog();
    await refresh();
  } catch (exception) {
    error.textContent = exception.message;
    error.hidden = false;
  }
}

async function deleteTransaction(item) {
  if (!window.confirm(`Excluir a transação “${item.description}”?`)) return;
  try {
    await request(`/api/transactions/${item.id}`, { method: "DELETE" });
    await refresh();
  } catch (error) {
    showError(error.message);
  }
}

function initialize() {
  const now = new Date();
  $("#month-picker").value = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  $("#new-transaction").addEventListener("click", () => openDialog());
  $("#empty-add").addEventListener("click", () => openDialog());
  $("#close-dialog").addEventListener("click", closeDialog);
  $("#cancel-dialog").addEventListener("click", closeDialog);
  $("#transaction-form").addEventListener("submit", saveTransaction);
  $("#transaction-form").querySelectorAll('input[name="transaction-type"]').forEach((input) =>
    input.addEventListener("change", updateFormFields));
  $("#month-picker").addEventListener("change", refresh);
  $("#distribution-kind").addEventListener("change", drawDistribution);
  $("#type-filter").addEventListener("change", refresh);
  $("#classification-filter").addEventListener("change", refresh);
  $("#search-filter").addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(refresh, 180);
  });
  $("#transaction-dialog").addEventListener("click", (event) => {
    if (event.target === $("#transaction-dialog")) closeDialog();
  });
  $("#transaction-dialog").addEventListener("close", () => {
    $("#transaction-form").reset();
    $("#transaction-id").value = "";
    $("#form-error").hidden = true;
  });
  window.addEventListener("resize", () => {
    if (currentDashboard) drawTrend();
  });
  refresh();
}

document.addEventListener("DOMContentLoaded", initialize);
