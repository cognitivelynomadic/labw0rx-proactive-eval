"use strict";

const HOLD_SECONDS = 15 * 60;
const HOLD_CLOCK_MARGIN_SECONDS = 2;
const SESSION_KEY = "fidget-lab.session";
const STEPS = ["placed", "reserved", "shipped"];
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

const state = {
  products: [],
  selectedSku: null,
  quantity: 1,
  order: null,
  serverOffset: 0,
  clockSynced: false,
  intents: new Map(),
  busy: false,
};

const $ = (id) => document.getElementById(id);
const money = (cents) => `$${(cents / 100).toFixed(2)}`;
const nowServer = () => Math.floor(Date.now() / 1000) + state.serverOffset;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "style") {
      for (const [prop, v] of Object.entries(value)) node.style.setProperty(prop.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`), v);
    }
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child != null) node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

/* ---------- API ---------- */

class ApiError extends Error {
  constructor(code, message, status) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

// Storage can be blocked by browser policy; fall back to an in-memory session.
function readStoredSession() {
  try { return sessionStorage.getItem(SESSION_KEY); } catch { return null; }
}

function storeSession(token) {
  try { sessionStorage.setItem(SESSION_KEY, token); } catch { /* keep in memory only */ }
}

let sessionToken = readStoredSession();
let sessionRequest;

async function getSession(rejectedToken = null) {
  if (sessionRequest) return sessionRequest;
  if (sessionToken && sessionToken !== rejectedToken) return sessionToken;
  sessionRequest = request("session.start", {}, null, 2).then(({ token }) => {
    sessionToken = token;
    storeSession(token);
    return token;
  }).finally(() => {
    sessionRequest = null;
  });
  return sessionRequest;
}

async function api(event, data = {}, { retries = 2 } = {}) {
  const token = await getSession();
  try {
    return await request(event, data, token, retries);
  } catch (err) {
    if (err.status !== 401) throw err;
    return request(event, data, await getSession(token), retries);
  }
}

// Network failures are retried with the identical body (and request_id), so
// the server's idempotency guarantees a retry never double-applies.
async function request(event, data, token, retries) {
  const body = JSON.stringify({ event, data });
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  for (let attempt = 0; ; attempt++) {
    let response;
    try {
      response = await fetch("/api", { method: "POST", headers, body });
    } catch (err) {
      if (attempt < retries) {
        await new Promise((r) => setTimeout(r, 300 * 2 ** attempt));
        continue;
      }
      throw new ApiError("network_error", "Can't reach the server. Your request is safe to retry.");
    }
    syncServerClock(response);
    let payload;
    try {
      payload = await response.json();
    } catch {
      throw new ApiError("bad_response", `Unexpected server response (HTTP ${response.status}).`);
    }
    if (!payload.ok) throw new ApiError(payload.error.code, payload.error.message, response.status);
    return payload.result;
  }
}

// Hold deadlines are absolute server epoch seconds, so track the offset
// between the browser clock and the server's Date header on every response.
function syncServerClock(response) {
  const serverMs = Date.parse(response.headers.get("Date") || "");
  if (Number.isNaN(serverMs)) return;
  // Date is truncated to the second, so compare against its midpoint, and
  // ignore ±1 s jitter once synced to keep countdowns steady.
  const offset = Math.round((serverMs + 500 - Date.now()) / 1000);
  if (!state.clockSynced || Math.abs(offset - state.serverOffset) > 1) {
    state.serverOffset = offset;
    state.clockSynced = true;
  }
}

// One request_id per user intent. It survives failed or unreadable attempts
// so a manual retry or double-click replays instead of re-applying; it is
// dropped once the server has answered.
function intentId(key) {
  if (!state.intents.has(key)) state.intents.set(key, newRequestId());
  return state.intents.get(key);
}

// crypto.randomUUID only exists in secure contexts (HTTPS or localhost);
// getRandomValues also works when the app is opened over plain LAN HTTP.
function newRequestId() {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const hex = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

async function mutate(key, event, data) {
  const request_id = intentId(key);
  try {
    const result = await api(event, { ...data, request_id });
    state.intents.delete(key);
    return result;
  } catch (err) {
    // Keep the ID unless the server definitely answered; an unreadable
    // response may still have applied, so a retry must replay it.
    if (err.code !== "network_error" && err.code !== "bad_response") state.intents.delete(key);
    throw err;
  }
}

/* ---------- Catalog ---------- */

async function loadCatalog({ animate = false } = {}) {
  state.products = await api("catalog.list");
  renderCount();
  renderGrid(animate);
  renderOrderForm();
}

function renderCount() {
  const inStock = state.products.filter((p) => p.stock > 0).length;
  $("product-count").textContent = `${state.products.length} products · ${inStock} in stock`;
}

function renderGrid(animate) {
  const grid = $("product-grid");
  grid.setAttribute("aria-busy", "false");
  grid.replaceChildren(
    ...state.products.map((p, i) => {
      const soldOut = p.stock === 0;
      const card = el(
        "button",
        {
          type: "button",
          class: "card",
          role: "listitem",
          "data-sku": p.sku,
          "aria-pressed": String(p.sku === state.selectedSku),
          "aria-disabled": String(soldOut),
          "aria-label": `${p.name}, ${money(p.price_cents)}, ${p.stock === 0 ? "sold out" : `${p.stock} in stock`}`,
          style: { "--tint": p.color, "--i": i, ...(animate ? {} : { animation: "none" }) },
          onclick: () => selectProduct(p.sku),
        },
        el(
          "span",
          { class: "tile" },
          el("span", { class: "emoji", "aria-hidden": "true" }, p.emoji),
          stockTag(p),
          el("span", { class: "chosen", "aria-hidden": "true" }, "✓"),
        ),
        el(
          "span",
          { class: "info" },
          el("h3", {}, p.name),
          el("p", { class: "tagline" }, p.tagline),
          el("span", { class: "price" }, money(p.price_cents)),
        ),
      );
      return card;
    }),
  );
}

function stockTag(p) {
  if (p.stock === 0) return el("span", { class: "tag out" }, "Sold out");
  if (p.stock <= 5) return el("span", { class: "tag low" }, `Only ${p.stock} left`);
  return null;
}

function selectProduct(sku) {
  const product = state.products.find((p) => p.sku === sku);
  if (!product || product.stock === 0) return;
  state.selectedSku = sku;
  state.quantity = Math.min(Math.max(state.quantity, 1), product.stock);
  document.querySelectorAll(".card").forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.sku === sku)));
  const emoji = $("selected-emoji");
  emoji.classList.remove("pop");
  void emoji.offsetWidth;
  emoji.classList.add("pop");
  renderOrderForm();
}

/* ---------- Order form ---------- */

function selectedProduct() {
  return state.products.find((p) => p.sku === state.selectedSku) || null;
}

function renderOrderForm() {
  const p = selectedProduct();
  if (p && state.quantity > p.stock) state.quantity = Math.max(1, p.stock);
  $("selected-emoji").textContent = p ? p.emoji : "🛍️";
  $("selected-emoji").style.background = p ? `color-mix(in srgb, ${p.color} 15%, #fff)` : "";
  $("selected-name").textContent = p ? p.name : "Choose a toy";
  $("selected-meta").textContent = p ? `${money(p.price_cents)} each · ${p.stock} in stock` : "Select a product to get started.";
  $("qty").textContent = state.quantity;
  $("qty-dec").disabled = !p || state.quantity <= 1;
  $("qty-inc").disabled = !p || state.quantity >= p.stock;
  $("total").textContent = money(p ? p.price_cents * state.quantity : 0);
  const boxes = p ? Math.ceil(state.quantity / p.per_box) : 0;
  $("box-hint").textContent = p ? `Ships in ${boxes} box${boxes === 1 ? "" : "es"} (${p.per_box} per box)` : "\u00a0";
  $("place-btn").disabled = !p || p.stock === 0 || state.busy;
}

function stepQuantity(delta) {
  const p = selectedProduct();
  if (!p) return;
  const next = Math.min(Math.max(state.quantity + delta, 1), p.stock);
  if (next === state.quantity) return;
  state.quantity = next;
  const qty = $("qty");
  qty.classList.remove("bump-up", "bump-down");
  void qty.offsetWidth;
  qty.classList.add(delta > 0 ? "bump-up" : "bump-down");
  renderOrderForm();
}

function setBusy(button, busy) {
  state.busy = busy;
  button.disabled = busy;
  button.setAttribute("aria-busy", String(busy));
  document.querySelectorAll("[data-action]").forEach((b) => (b.disabled = busy || b.dataset.locked === "true"));
}

async function placeOrder(event) {
  event.preventDefault();
  const p = selectedProduct();
  const button = $("place-btn");
  if (!p || state.busy) return;
  setBusy(button, true);
  try {
    const order = await mutate(`place:${p.sku}:${state.quantity}`, "orders.place", { sku: p.sku, quantity: state.quantity });
    showOrder(order);
    celebrate(order);
    await loadCatalog();
  } catch (err) {
    showError(err);
  } finally {
    setBusy(button, false);
    renderOrderForm();
  }
}

/* ---------- Order status ---------- */

function showOrder(order) {
  state.order = order;
  renderStatus(true);
}

function renderStatus(swap = false) {
  const order = state.order;
  const body = $("status-body");
  if (!order) return;
  const halted = order.status === "cancelled" || order.status === "expired";
  const reached = halted ? Math.max(...order.history.map((h) => STEPS.indexOf(h.status))) : STEPS.indexOf(order.status);
  const product = state.products.find((p) => p.sku === order.sku);

  const progress = el("span", { class: "progress" });
  const timeline = el(
    "ol",
    { class: `timeline${halted ? " halted" : ""}`, "aria-label": `Order progress: ${order.status}` },
    progress,
    STEPS.map((step, i) =>
      el(
        "li",
        { class: [i <= reached ? "done" : "", i === reached && !halted && step !== "shipped" ? "current" : ""].join(" ").trim() },
        el("span", { class: "dot", "aria-hidden": "true" }, i < reached || order.status === "shipped" ? "✓" : i + 1),
        step[0].toUpperCase() + step.slice(1),
      ),
    ),
  );

  let holdText = "—";
  if (order.status === "reserved") holdText = formatRemaining(order.expires_s - nowServer());
  else if (order.status === "expired") holdText = "Expired";

  const facts = el(
    "dl",
    { class: "facts" },
    fact("Item", `${product ? product.emoji + " " : ""}${order.name} × ${order.quantity}`),
    fact("Total", money(order.total_cents)),
    fact("Hold", holdText, "hold"),
    fact("Boxes", order.boxes == null ? "—" : order.boxes, "boxes"),
  );

  const can = {
    reserve: order.status === "placed" || order.status === "expired",
    ship: order.status === "reserved",
    cancel: ["placed", "reserved", "expired"].includes(order.status),
  };
  const actions = el(
    "div",
    { class: "actions" },
    actionButton("reserve", "Reserve", can.reserve, "secondary"),
    actionButton("ship", "Ship", can.ship, "primary"),
    actionButton("cancel", "Cancel", can.cancel, "danger"),
  );

  const content = el(
    "div",
    { class: swap ? "fade-swap" : "" },
    el(
      "div",
      { class: "order-head" },
      el("span", { class: "order-id" }, order.order_id),
      el("span", { class: `badge ${order.status}` }, order.status),
    ),
    el("p", { class: "muted small" }, `Placed ${new Date(order.created_s * 1000).toLocaleTimeString()}`),
    timeline,
    facts,
    actions,
  );
  // Re-renders replace the timeline, so start the new bar where the old one
  // was drawn (mid-transition included) and let the CSS transition carry it.
  const previous = body.dataset.orderId === order.order_id ? body.querySelector(".timeline .progress") : null;
  const startWidth = previous ? getComputedStyle(previous).width : "0px";
  body.replaceChildren(content);
  body.dataset.orderId = order.order_id;
  const pct = (Math.max(reached, 0) / (STEPS.length - 1)) * 66.68;
  progress.style.transition = "none";
  progress.style.width = startWidth;
  void progress.offsetWidth;
  progress.style.transition = "";
  progress.style.width = `${pct}%`;
}

function fact(label, value, cls = "") {
  return el("div", { class: `fact ${cls}`.trim() }, el("dt", {}, label), el("dd", {}, value));
}

function actionButton(action, label, enabled, tone) {
  return el(
    "button",
    {
      type: "button",
      class: `btn btn-${tone}`,
      "data-action": action,
      "data-locked": String(!enabled),
      disabled: !enabled || state.busy,
      onclick: (e) => runAction(action, e.currentTarget),
    },
    label,
  );
}

function formatRemaining(seconds) {
  if (seconds <= 0) return "Expired";
  const m = Math.floor(seconds / 60);
  const s = String(seconds % 60).padStart(2, "0");
  return `${m}:${s} left`;
}

async function runAction(action, button) {
  const order = state.order;
  if (!order || state.busy) return;
  setBusy(button, true);
  try {
    let updated;
    if (action === "reserve") {
      updated = await mutate(`reserve:${order.order_id}`, "orders.reserve", {
        order_id: order.order_id,
        expires_s: nowServer() + HOLD_SECONDS - HOLD_CLOCK_MARGIN_SECONDS,
      });
      toast("ok", "Stock held", `${order.quantity} × ${order.name} reserved for 15 minutes.`);
    } else if (action === "ship") {
      updated = await mutate(`ship:${order.order_id}`, "orders.ship", { order_id: order.order_id });
      toast("ok", "Shipped", `Packed into ${updated.boxes} box${updated.boxes === 1 ? "" : "es"}.`);
    } else {
      updated = await mutate(`cancel:${order.order_id}`, "orders.cancel", { order_id: order.order_id });
      toast("ok", "Cancelled", `${order.order_id} cancelled and stock restored.`);
    }
    showOrder(updated);
  } catch (err) {
    showError(err);
    await refreshOrder();
  } finally {
    setBusy(button, false);
    await loadCatalog().catch(() => {});
    if (state.order) renderStatus();
  }
}

async function refreshOrder() {
  if (!state.order) return;
  try {
    state.order = await api("orders.status", { order_id: state.order.order_id });
  } catch {
    /* keep last known state */
  }
}

async function trackOrder(event) {
  event.preventDefault();
  const id = $("track-input").value.trim().toUpperCase();
  if (!id) return;
  try {
    showOrder(await api("orders.status", { order_id: id }));
    $("track-input").value = "";
  } catch (err) {
    showError(err);
  }
}

/* ---------- Feedback ---------- */

function toast(kind, title, message) {
  const node = el(
    "div",
    { class: `toast ${kind}` },
    el("span", { class: "icon", "aria-hidden": "true" }, kind === "ok" ? "✓" : "!"),
    el("div", {}, el("strong", {}, title), message),
  );
  $("toasts").append(node);
  setTimeout(() => {
    node.classList.add("leaving");
    node.addEventListener("animationend", () => node.remove(), { once: true });
    setTimeout(() => node.remove(), 600);
  }, 5000);
}

function showError(err) {
  const titles = {
    insufficient_stock: "Not enough stock",
    invalid_state: "Can't do that yet",
    not_found: "Not found",
    invalid_request: "Check your input",
    idempotency_conflict: "Duplicate request",
    network_error: "Connection problem",
  };
  toast("error", titles[err.code] || "Something went wrong", err.message || "Unexpected error.");
}

function celebrate(order) {
  $("success-text").textContent = `${order.order_id} · ${order.quantity} × ${order.name} · ${money(order.total_cents)}`;
  const modal = $("success-modal");
  modal.hidden = false;
  setBackgroundInert(true);
  $("success-close").focus();
}

// Keep keyboard and assistive-tech focus inside the dialog while it is open.
function setBackgroundInert(inert) {
  for (const node of document.body.children) {
    if (node.id !== "success-modal" && node.id !== "toasts") node.inert = inert;
  }
}

function closeModal() {
  $("success-modal").hidden = true;
  setBackgroundInert(false);
  $("status-panel").scrollIntoView({ behavior: reducedMotion.matches ? "auto" : "smooth", block: "nearest" });
  $("status-title").focus({ preventScroll: true });
}

/* ---------- Boot ---------- */

function tick() {
  if (!state.order || state.order.status !== "reserved") return;
  const remaining = state.order.expires_s - nowServer();
  const hold = document.querySelector(".fact.hold dd");
  if (hold) hold.textContent = formatRemaining(remaining);
  if (remaining <= 0) refreshOrder().then(() => loadCatalog()).then(() => renderStatus(true));
}

document.addEventListener("DOMContentLoaded", async () => {
  $("qty-inc").addEventListener("click", () => stepQuantity(1));
  $("qty-dec").addEventListener("click", () => stepQuantity(-1));
  $("order-form").addEventListener("submit", placeOrder);
  $("track-form").addEventListener("submit", trackOrder);
  $("success-close").addEventListener("click", closeModal);
  $("success-modal").addEventListener("click", (e) => e.target.id === "success-modal" && closeModal());
  document.addEventListener("keydown", (e) => {
    if ($("success-modal").hidden) return;
    if (e.key === "Escape") closeModal();
    else if (e.key === "Tab") {
      e.preventDefault();
      $("success-close").focus();
    }
  });
  setInterval(tick, 1000);
  try {
    await loadCatalog({ animate: true });
  } catch (err) {
    $("product-grid").setAttribute("aria-busy", "false");
    showError(err);
  }
});
