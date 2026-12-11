let currentFilter = "open";
let currentTab = "tickets";

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const toast = document.getElementById("toast");
  toast.textContent = msg;
  toast.classList.remove("hidden");
  setTimeout(() => toast.classList.add("hidden"), 2600);
}

function statusBadge(status) {
  const s = (status || "").toLowerCase();
  return `<span class="badge badge-${escapeHtml(s)}">${escapeHtml(s.toUpperCase())}</span>`;
}

function formatINRShort(amount) {
  if (amount >= 100000) return `₹${(amount / 100000).toFixed(2)}L`;
  if (amount >= 1000) return `₹${(amount / 1000).toFixed(1)}K`;
  return `₹${amount}`;
}

async function loadStats() {
  const res = await fetch("/api/stats");
  const data = await res.json();
  document.getElementById("statOrders").textContent = data.total_orders;
  document.getElementById("statRevenue").textContent = formatINRShort(data.total_revenue || 0);
  document.getElementById("statAvgOrder").textContent = `₹${Math.round(data.avg_order_value || 0)}`;
  document.getElementById("statOpenTickets").textContent = data.open_tickets;
  document.getElementById("statDelayed").textContent = data.delayed_shipped_orders;
  document.getElementById("statRepeat").textContent = data.repeat_ticket_customers;
  document.getElementById("asOfBadge").textContent = `As of: ${data.as_of_date}`;
}

function buildSmoothPath(points) {
  if (!points.length) return "";
  if (points.length === 1) return `M ${points[0][0]} ${points[0][1]}`;
  let d = `M ${points[0][0]} ${points[0][1]}`;
  for (let i = 0; i < points.length - 1; i++) {
    const [x0, y0] = points[i];
    const [x1, y1] = points[i + 1];
    const cx = (x0 + x1) / 2;
    d += ` C ${cx} ${y0}, ${cx} ${y1}, ${x1} ${y1}`;
  }
  return d;
}

function renderTrendChart(trend) {
  const container = document.getElementById("trendChart");
  if (!trend || !trend.length) {
    container.innerHTML = `<p class="empty-state">No trend data available.</p>`;
    return;
  }

  const w = 740;
  const h = 195;
  const padL = 36;
  const padR = 46;
  const padT = 18;
  const padB = 30;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  const maxOrders = Math.max(...trend.map((d) => d.orders), 1);
  const maxRev = Math.max(...trend.map((d) => d.revenue), 1);

  const orderPts = trend.map((d, i) => {
    const x = padL + (trend.length === 1 ? innerW / 2 : (i / (trend.length - 1)) * innerW);
    const y = padT + innerH - (d.orders / maxOrders) * innerH;
    return [x.toFixed(1), y.toFixed(1)];
  });

  const revPts = trend.map((d, i) => {
    const x = padL + (trend.length === 1 ? innerW / 2 : (i / (trend.length - 1)) * innerW);
    const y = padT + innerH - (d.revenue / maxRev) * innerH;
    return [x.toFixed(1), y.toFixed(1)];
  });

  const orderPath = buildSmoothPath(orderPts.map(([x, y]) => [Number(x), Number(y)]));
  const revPath = buildSmoothPath(revPts.map(([x, y]) => [Number(x), Number(y)]));

  const xLabels = trend
    .map((d, i) => {
      if (trend.length > 8 && i % 2 !== 0 && i !== trend.length - 1) return "";
      const x = padL + (trend.length === 1 ? innerW / 2 : (i / (trend.length - 1)) * innerW);
      return `<text x="${x.toFixed(1)}" y="${h - 8}" text-anchor="middle" fill="#a69f96" font-size="10">${escapeHtml(d.day.slice(5))}</text>`;
    })
    .join("");

  const gridLines = [0.25, 0.5, 0.75, 1]
    .map((frac) => {
      const y = (padT + innerH * (1 - frac)).toFixed(1);
      const ordLbl = Math.round(maxOrders * frac);
      const revLbl = `${Math.round((maxRev * frac) / 1000)}K`;
      return `
        <line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-dasharray="3 4"/>
        <text x="${padL - 8}" y="${Number(y) + 3}" text-anchor="end" fill="#8b847b" font-size="10">${ordLbl}</text>
        <text x="${w - padR + 8}" y="${Number(y) + 3}" text-anchor="start" fill="#f2b372" font-size="10">₹${revLbl}</text>
      `;
    })
    .join("");

  const dots = orderPts
    .map(
      ([x, y], i) =>
        `<circle cx="${x}" cy="${y}" r="2.8" fill="#f8f6f2"><title>${escapeHtml(trend[i].day)}: ${trend[i].orders} orders · ₹${trend[i].revenue}</title></circle>`
    )
    .join("");

  container.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="auto" role="img" aria-label="Orders and Revenue Trend">
      ${gridLines}
      <path d="${revPath}" fill="none" stroke="#f2b372" stroke-width="2.4" stroke-linecap="round"/>
      <path d="${orderPath}" fill="none" stroke="#f8f6f2" stroke-width="2.2" stroke-linecap="round"/>
      ${dots}
      ${xLabels}
    </svg>
  `;
}

function renderStatusDonut(statuses) {
  const container = document.getElementById("statusDonutChart");
  if (!statuses || !statuses.length) {
    container.innerHTML = `<p class="empty-state">No status data.</p>`;
    return;
  }
  const palette = {
    delivered: "#f2b372",
    shipped: "#f7d0a6",
    packed: "#4b4b53",
    returned: "#e27d60",
  };
  const r = 46;
  const cx = 64;
  const cy = 64;
  const circ = 2 * Math.PI * r;
  let offset = 0;

  const segments = statuses
    .map((s) => {
      const len = (s.pct / 100) * circ;
      const color = palette[s.status] || "#8b847b";
      const seg = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="transparent" stroke="${color}" stroke-width="22" stroke-dasharray="${len.toFixed(2)} ${(circ - len).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 ${cx} ${cy})"><title>${escapeHtml(s.status)}: ${s.count} (${s.pct}%)</title></circle>`;
      offset += len;
      return seg;
    })
    .join("");

  const legend = statuses
    .map(
      (s) => `
      <div class="donut-legend-row">
        <span class="donut-swatch" style="background:${palette[s.status] || "#8b847b"}"></span>
        <span><strong>${escapeHtml(s.status.charAt(0).toUpperCase() + s.status.slice(1))}</strong> · ${s.pct}% (${s.count})</span>
      </div>
    `
    )
    .join("");

  container.innerHTML = `
    <svg width="132" height="132" viewBox="0 0 128 128" aria-label="Orders by Status">
      ${segments}
    </svg>
    <div class="donut-legend">${legend}</div>
  `;
}

function renderProductBars(products) {
  const container = document.getElementById("productBarChart");
  if (!products || !products.length) {
    container.innerHTML = `<p class="empty-state">No product data.</p>`;
    return;
  }
  const maxRev = Math.max(...products.map((p) => p.revenue), 1);
  container.innerHTML = products
    .map((p) => {
      const pct = Math.max(8, Math.round((p.revenue / maxRev) * 100));
      return `
        <div class="bar-row">
          <span class="bar-name" title="${escapeHtml(p.product)}">${escapeHtml(p.product)}</span>
          <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
          <span class="bar-val">${formatINRShort(p.revenue)}</span>
        </div>
      `;
    })
    .join("");
}

async function loadAnalytics() {
  const res = await fetch("/api/analytics");
  const data = await res.json();
  renderTrendChart(data.daily_trend);
  renderStatusDonut(data.by_status);
  renderProductBars(data.by_product);
}

async function runSearch(query) {
  const container = document.getElementById("searchResults");
  const latencyEl = document.getElementById("searchLatency");
  const trimmed = query.trim();
  if (!trimmed) {
    container.innerHTML = "";
    latencyEl.textContent = "Ready";
    return;
  }

  const res = await fetch(`/api/search?q=${encodeURIComponent(trimmed)}`);
  const data = await res.json();
  latencyEl.textContent = `${data.orders.length} orders · ${data.query_ms} ms`;

  if (!data.orders.length) {
    container.innerHTML = `<p class="empty-state">No orders found matching "<strong>${escapeHtml(trimmed)}</strong>".</p>`;
    return;
  }

  const rowsHtml = data.orders
    .map((o) => {
      const delayBadge = o.is_delayed
        ? `<span class="badge badge-delayed">SHIPPED &gt;7D (${o.days_old}d)</span>`
        : "";
      const ticketBadge =
        o.open_ticket_count > 1
          ? `<span class="badge badge-repeat">${o.open_ticket_count} OPEN TICKETS</span>`
          : "";
      return `
        <tr class="${o.is_delayed ? "row-delayed" : ""}">
          <td><strong>${escapeHtml(o.order_id)}</strong></td>
          <td>${escapeHtml(o.customer_name)}<br><small>${escapeHtml(o.customer_phone)}</small></td>
          <td>${escapeHtml(o.created_at.replace("T", " "))}</td>
          <td>${statusBadge(o.status)} ${delayBadge} ${ticketBadge}</td>
          <td>${escapeHtml(o.courier || "-")}</td>
          <td>${escapeHtml(o.awb || "-")}</td>
          <td>${escapeHtml(o.items)}</td>
          <td>₹${escapeHtml(o.total)}</td>
          <td>${escapeHtml(o.pincode)}</td>
        </tr>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Order ID</th>
            <th>Customer</th>
            <th>Created (Newest First)</th>
            <th>Status &amp; Flags</th>
            <th>Courier</th>
            <th>AWB</th>
            <th>Items</th>
            <th>Total</th>
            <th>Pin Code</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    </div>
  `;
}

async function loadTickets(filter = currentFilter) {
  currentFilter = filter;
  const res = await fetch(`/api/tickets?filter=${encodeURIComponent(filter)}`);
  const data = await res.json();
  const pane = document.getElementById("ticketsPane");

  if (!data.tickets.length) {
    pane.innerHTML = `<p class="empty-state">No tickets in this filter.</p>`;
    return;
  }

  pane.innerHTML = data.tickets
    .map((t) => {
      const o = t.latest_order;
      const flagged = t.is_delayed || t.has_multiple_open_tickets;
      const flagsHtml = [
        t.is_delayed ? `<span class="badge badge-delayed">SHIPPED &gt;7D (${o.days_old}d)</span>` : "",
        t.has_multiple_open_tickets
          ? `<span class="badge badge-repeat">${t.open_ticket_count} OPEN TICKETS</span>`
          : "",
      ]
        .filter(Boolean)
        .join(" ");

      const orderBox = o
        ? `
          <div class="order-summary-box">
            <p>
              <strong>Latest Order:</strong> ${escapeHtml(o.order_id)} &nbsp; ${statusBadge(o.status)}
              ${o.is_delayed ? `<span class="badge badge-delayed">${o.days_old}d old</span>` : ""}
            </p>
            <p><strong>Customer:</strong> ${escapeHtml(o.customer_name)} (${escapeHtml(o.customer_phone)}) · ${t.total_orders} total order(s)</p>
            <p><strong>Items:</strong> ${escapeHtml(o.items)} (₹${escapeHtml(o.total)})</p>
            <p><strong>Courier / AWB:</strong> ${escapeHtml(o.courier || "Pending")} / ${escapeHtml(o.awb || "N/A")}</p>
            <p><strong>Ordered At:</strong> ${escapeHtml(o.created_at.replace("T", " "))}</p>
            <button type="button" class="chip lookup-btn" data-phone="${escapeHtml(t.customer_phone)}">
              View all orders for ${escapeHtml(t.customer_phone)}
            </button>
          </div>
        `
        : `<div class="order-summary-box"><p>No orders found for ${escapeHtml(t.customer_phone)}</p></div>`;

      return `
        <article class="ticket-card ${flagged ? "ticket-flagged" : ""}" data-ticket-id="${escapeHtml(t.ticket_id)}">
          <div class="ticket-top">
            <div class="ticket-meta">
              <strong>${escapeHtml(t.ticket_id)}</strong>
              <span class="badge badge-channel">${escapeHtml(t.channel)}</span>
              <span>${escapeHtml(t.created_at.replace("T", " "))}</span>
              ${flagsHtml}
            </div>
            <span class="badge ${t.status === "open" ? "badge-packed" : "badge-delivered"}">
              ${escapeHtml(t.status.toUpperCase())}
            </span>
          </div>
          <div class="ticket-body">
            <div>
              <div class="customer-msg">
                <strong>Customer Message:</strong><br>${escapeHtml(t.message)}
              </div>
              ${orderBox}
            </div>
            <div class="reply-box">
              <label for="reply-${escapeHtml(t.ticket_id)}"><strong>Suggested Reply (editable):</strong></label>
              <textarea id="reply-${escapeHtml(t.ticket_id)}">${escapeHtml(t.suggested_reply)}</textarea>
              <div class="reply-actions">
                <button type="button" class="btn btn-primary send-resolve-btn" data-id="${escapeHtml(t.ticket_id)}">
                  Send &amp; Resolve
                </button>
                <button type="button" class="btn btn-secondary save-draft-btn" data-id="${escapeHtml(t.ticket_id)}">
                  Save Draft
                </button>
                <button type="button" class="btn btn-ghost copy-btn" data-id="${escapeHtml(t.ticket_id)}">
                  Copy
                </button>
              </div>
            </div>
          </div>
        </article>
      `;
    })
    .join("");
}

async function loadDelayedOrders() {
  const res = await fetch("/api/delayed-orders");
  const data = await res.json();
  const pane = document.getElementById("delayedPane");

  if (!data.orders.length) {
    pane.innerHTML = `<p class="empty-state">No delayed shipped orders (&gt;7 days) found.</p>`;
    return;
  }

  const rows = data.orders
    .map(
      (o) => `
      <tr class="row-delayed">
        <td><strong>${escapeHtml(o.order_id)}</strong></td>
        <td>${escapeHtml(o.customer_name)}<br><small>${escapeHtml(o.customer_phone)}</small></td>
        <td>${escapeHtml(o.created_at.replace("T", " "))}</td>
        <td><span class="badge badge-delayed">${o.days_old} days</span></td>
        <td>${escapeHtml(o.courier)}</td>
        <td>${escapeHtml(o.awb)}</td>
        <td>${escapeHtml(o.items)}</td>
        <td>
          <button type="button" class="chip lookup-btn" data-phone="${escapeHtml(o.customer_phone)}">Inspect</button>
        </td>
      </tr>
    `
    )
    .join("");

  pane.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Order ID</th>
          <th>Customer</th>
          <th>Shipped / Created</th>
          <th>Age</th>
          <th>Courier</th>
          <th>AWB</th>
          <th>Items</th>
          <th>Action</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function switchTab(tab) {
  currentTab = tab;
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  const isTickets = tab === "tickets";
  const isDelayed = tab === "delayed";
  const isChat = tab === "chat";
  document.querySelectorAll(".mode-btn").forEach((b) => {
    b.classList.toggle("active", isChat ? b.dataset.mode === "chat" : b.dataset.mode === "support");
  });
  document.getElementById("heroOverview").classList.toggle("hidden", isChat);
  document.querySelector(".search-panel").classList.toggle("hidden", isChat);
  document.getElementById("ticketsPane").classList.toggle("hidden", !isTickets);
  document.getElementById("ticketFilters").classList.toggle("hidden", !isTickets);
  document.getElementById("delayedPane").classList.toggle("hidden", !isDelayed);
  document.getElementById("chatPane").classList.toggle("hidden", !isChat);
  if (isDelayed) {
    loadDelayedOrders();
  }
}

async function sendChatQuestion(question) {
  const trimmed = question.trim();
  if (!trimmed) return;
  const messagesEl = document.getElementById("chatMessages");
  const sendBtn = document.getElementById("chatSendBtn");

  if (messagesEl.querySelector(".empty-state")) {
    messagesEl.innerHTML = "";
  }

  const userDiv = document.createElement("div");
  userDiv.className = "chat-bubble chat-user";
  userDiv.innerHTML = `<strong>Customer:</strong> ${escapeHtml(trimmed)}`;
  messagesEl.appendChild(userDiv);

  sendBtn.disabled = true;
  sendBtn.textContent = "Thinking...";
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: trimmed }),
    });
    const data = await res.json();
    const botDiv = document.createElement("div");
    botDiv.className = "chat-bubble chat-bot";
    if (!res.ok) {
      botDiv.innerHTML = `<strong>Brew Buddy Error:</strong> ${escapeHtml(data.error || "Request failed")}`;
    } else {
      const kbList = (data.retrieved_ids || []).join(", ") || "none";
      botDiv.innerHTML = `
        <div><strong>Brew Buddy:</strong> ${escapeHtml(data.answer)}</div>
        <div class="chat-meta">
          route: <code>${escapeHtml(data.route)}</code> ·
          model: <code>${escapeHtml(data.model)}</code> ·
          kb: <code>${escapeHtml(kbList)}</code> ·
          tokens: <code>${data.input_tokens} in / ${data.output_tokens} out</code> ·
          latency: <code>${data.latency_s}s</code>
        </div>
      `;
    }
    messagesEl.appendChild(botDiv);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  } finally {
    sendBtn.disabled = false;
    sendBtn.textContent = "Ask Brew Buddy";
  }
}

document.getElementById("searchForm").addEventListener("submit", (e) => {
  e.preventDefault();
  runSearch(document.getElementById("searchInput").value);
});

document.getElementById("chatForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = document.getElementById("chatInput");
  const q = input.value;
  input.value = "";
  sendChatQuestion(q);
});

document.querySelectorAll(".chat-sample").forEach((chip) => {
  chip.addEventListener("click", () => {
    sendChatQuestion(chip.dataset.question);
  });
});

document.getElementById("clearSearchBtn").addEventListener("click", () => {
  document.getElementById("searchInput").value = "";
  runSearch("");
});

document.querySelectorAll(".chip[data-query]").forEach((chip) => {
  chip.addEventListener("click", () => {
    const q = chip.dataset.query;
    document.getElementById("searchInput").value = q;
    runSearch(q);
  });
});

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

document.querySelectorAll(".mode-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    switchTab(btn.dataset.mode === "chat" ? "chat" : "tickets");
  });
});

document.getElementById("reloadCsvBtn").addEventListener("click", async () => {
  const res = await fetch("/api/sync-csv", { method: "POST" });
  if (res.ok) {
    showToast("Reloaded orders & tickets from CSV");
    await loadStats();
    await loadAnalytics();
    await loadTickets(currentFilter);
  }
});

document.querySelectorAll(".filter-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    loadTickets(btn.dataset.filter);
  });
});

document.getElementById("cardDelayed").addEventListener("click", () => {
  switchTab("delayed");
});

document.getElementById("cardRepeat").addEventListener("click", () => {
  switchTab("tickets");
  document.querySelectorAll(".filter-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.filter === "repeat");
  });
  loadTickets("repeat");
});

document.body.addEventListener("click", async (e) => {
  const lookupBtn = e.target.closest(".lookup-btn");
  if (lookupBtn) {
    const phone = lookupBtn.dataset.phone;
    document.getElementById("searchInput").value = phone;
    await runSearch(phone);
    document.querySelector(".search-panel").scrollIntoView({ behavior: "smooth" });
    return;
  }

  const copyBtn = e.target.closest(".copy-btn");
  if (copyBtn) {
    const textarea = document.getElementById(`reply-${copyBtn.dataset.id}`);
    await navigator.clipboard.writeText(textarea.value);
    showToast(`Copied reply for ${copyBtn.dataset.id}`);
    return;
  }

  const sendBtn = e.target.closest(".send-resolve-btn");
  const draftBtn = e.target.closest(".save-draft-btn");
  if (sendBtn || draftBtn) {
    const btn = sendBtn || draftBtn;
    const ticketId = btn.dataset.id;
    const resolve = Boolean(sendBtn);
    const reply = document.getElementById(`reply-${ticketId}`).value;
    const res = await fetch(`/api/tickets/${encodeURIComponent(ticketId)}/reply`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reply, resolve }),
    });
    if (res.ok) {
      showToast(resolve ? `${ticketId} resolved & reply saved` : `Draft saved for ${ticketId}`);
      await loadStats();
      await loadTickets(currentFilter);
    } else {
      const err = await res.json();
      showToast(err.error || "Failed to save reply");
    }
  }
});

loadStats();
loadAnalytics();
loadTickets("open");
