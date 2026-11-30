let adminToken = localStorage.getItem("adminToken") || null;

const els = {
  user: document.getElementById("adminUser"),
  pass: document.getElementById("adminPass"),
  form: document.getElementById("adminLoginForm"),
  loginBtn: document.getElementById("adminLoginBtn"),
  loginLabel: document.getElementById("adminLoginLabel"),
  loginSpinner: document.getElementById("adminLoginSpinner"),
  logoutBtn: document.getElementById("adminLogoutBtn"),
  msg: document.getElementById("adminLoginMsg"),
  loginCard: document.getElementById("adminLoginCard"),
  dashboard: document.getElementById("adminDashboard"),
  status: document.getElementById("adminStatus"),
  storage: document.getElementById("storageBadge"),
  usersTable: document.getElementById("usersTable"),
  jobsTable: document.getElementById("jobsTable"),
  jobLeads: document.getElementById("jobLeads"),
  jobLeadCount: document.getElementById("jobLeadCount"),
  userCount: document.getElementById("userCount"),
  jobCount: document.getElementById("jobCount"),
  leadCount: document.getElementById("leadCount"),
  pendingCount: document.getElementById("pendingCount"),
  approvedCount: document.getElementById("approvedCount"),
  storageDiagnostics: document.getElementById("storageDiagnostics"),
  cloudTableCounts: document.getElementById("cloudTableCounts"),
  diagnosticsNote: document.getElementById("diagnosticsNote"),
  diagRefreshBtn: document.getElementById("diagRefreshBtn"),
  leadAuditTable: document.getElementById("leadAuditTable"),
  leadAuditSummary: document.getElementById("leadAuditSummary"),
  systemLogs: document.getElementById("systemLogs"),
  logFooter: document.getElementById("logFooter"),
  logTabs: document.getElementById("logTabs"),
  logSearch: document.getElementById("logSearch"),
  logRefreshBtn: document.getElementById("logRefreshBtn"),
  logAutoRefresh: document.getElementById("logAutoRefresh")
};

let activeLogLevel = "ALL";
let logAutoRefreshTimer = null;

function authHeaders(extra = {}) {
  return adminToken ? { ...extra, "Authorization": `Bearer ${adminToken}` } : extra;
}

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, m => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"
  }[m]));
}

function showLoginError(message) {
  if (!els.msg) return;
  if (!message) {
    els.msg.classList.add("hidden");
    els.msg.textContent = "";
    return;
  }
  els.msg.textContent = message;
  els.msg.classList.remove("hidden");
}

function setAdminLoading(loading) {
  if (els.loginBtn) {
    els.loginBtn.disabled = loading;
    els.loginBtn.setAttribute("aria-busy", loading ? "true" : "false");
  }
  if (els.loginSpinner) els.loginSpinner.classList.toggle("hidden", !loading);
  if (els.loginLabel) els.loginLabel.textContent = loading ? "Signing in…" : "Sign In";
}

function logoutAdmin() {
  adminToken = null;
  setLogAutoRefresh(false);
  localStorage.removeItem("adminToken");
  if (els.dashboard) els.dashboard.classList.add("hidden");
  if (els.loginCard) els.loginCard.classList.remove("hidden");
  if (els.status) els.status.textContent = "Not logged in";
  if (els.logoutBtn) els.logoutBtn.classList.add("hidden");
  showLoginError("");
}

async function adminFetch(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: authHeaders(options.headers || {})
  });
  if (res.status === 401 || res.status === 403) {
    logoutAdmin();
    throw new Error("Admin session expired. Please sign in again.");
  }
  return res;
}

async function adminLogin() {
  const res = await fetch("/api/admin/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: els.user.value.trim(), password: els.pass.value })
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Login failed");
  adminToken = data.access_token;
  localStorage.setItem("adminToken", adminToken);
  els.status.textContent = "Logged in";
  els.loginCard.classList.add("hidden");
  els.dashboard.classList.remove("hidden");
  if (els.logoutBtn) els.logoutBtn.classList.remove("hidden");
  await loadAll();
}

async function loadStorage() {
  try {
    const res = await adminFetch("/api/admin/storage");
    if (!res.ok) return;
    const data = await res.json();
    if (!els.storage) return;
    if (data.connected) {
      els.storage.textContent = "Supabase connected";
      els.storage.className = "px-3 py-1.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200";
      els.storage.title = data.supabase_url || "";
    } else {
      els.storage.textContent = "Local fallback";
      els.storage.className = "px-3 py-1.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-200";
      els.storage.title = data.error || "Supabase unreachable. Data is stored in local SQLite.";
    }
  } catch {}
}

async function loadOverview() {
  const res = await adminFetch("/api/admin/overview");
  if (!res.ok) return;
  const data = await res.json();
  if (els.userCount) els.userCount.textContent = data.total_users ?? 0;
  if (els.jobCount) els.jobCount.textContent = data.total_jobs ?? 0;
  if (els.leadCount) els.leadCount.textContent = data.total_leads_scraped ?? 0;
  if (els.pendingCount) els.pendingCount.textContent = data.pending_users ?? 0;
  if (els.approvedCount) els.approvedCount.textContent = data.approved_users ?? 0;
}

async function loadPending() {
  const res = await adminFetch("/api/admin/pending-users");
  if (!res.ok) return;
  const data = await res.json();
  const pending = data.pending || [];
  const container = document.getElementById("pendingUsers");
  if (!container) return;
  container.innerHTML = pending.length ? pending.map(email => `
    <div class="flex items-center justify-between border border-blue-100 rounded-lg px-3 py-2 gap-3">
      <span class="truncate">${esc(email)}</span>
      <button data-approve="${esc(email)}" class="shrink-0 px-3 py-1 rounded-lg bg-blue-700 text-white text-xs font-bold">Approve</button>
    </div>
  `).join("") : '<span class="text-slate-500">No pending users.</span>';
  container.querySelectorAll("[data-approve]").forEach(btn => {
    btn.addEventListener("click", () => approveUser(btn.dataset.approve));
  });
}

async function approveUser(email) {
  const res = await adminFetch("/api/admin/approve", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email })
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    alert(data.detail || "Approve failed");
    return;
  }
  await loadAll();
}

async function saveLimit(email, value) {
  const limit = parseInt(value, 10);
  if (!Number.isFinite(limit) || limit < 1) {
    alert("Limit must be a positive number.");
    return;
  }
  const res = await adminFetch(`/api/admin/users/${encodeURIComponent(email)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, daily_limit: limit, approved: true })
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    alert(data.detail || "Update failed");
    return;
  }
  await loadAll();
}

async function loadUsers() {
  const res = await adminFetch("/api/admin/users?limit=200");
  if (!res.ok) return;
  const data = await res.json();
  const users = data.users || [];
  els.usersTable.innerHTML = users.map(u => `
    <tr>
      <td class="px-3 py-2 font-mono text-xs text-slate-500">${esc(u.id)}</td>
      <td class="px-3 py-2">${esc(u.name || "")}</td>
      <td class="px-3 py-2">${esc(u.email || "")}</td>
      <td class="px-3 py-2">
        <span class="px-2 py-0.5 rounded-full text-xs font-bold ${u.approved ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}">
          ${u.approved ? "Approved" : "Pending"}
        </span>
      </td>
      <td class="px-3 py-2">
        <div class="flex items-center gap-2">
          <input data-limit="${esc(u.email)}" type="number" min="1" max="1000000" value="${Number(u.daily_limit || 200)}"
                 class="w-24 rounded-lg border border-blue-100 px-2 py-1 text-xs" />
          <button data-save="${esc(u.email)}" class="px-2 py-1 rounded-lg bg-blue-700 text-white text-xs font-bold">Save</button>
        </div>
        <div class="text-[11px] text-slate-400 mt-1">${Number(u.daily_limit || 200) >= 1000000 ? "Unlimited" : "Leads / day"}</div>
      </td>
      <td class="px-3 py-2">
        ${u.approved ? '<span class="text-xs text-slate-400">—</span>' : `<button data-approve="${esc(u.email)}" class="px-2 py-1 rounded-lg bg-emerald-600 text-white text-xs font-bold">Approve</button>`}
      </td>
    </tr>
  `).join("") || '<tr><td colspan="6" class="px-3 py-4 text-center text-slate-500">No users yet.</td></tr>';

  els.usersTable.querySelectorAll("[data-save]").forEach(btn => {
    btn.addEventListener("click", () => {
      const email = btn.dataset.save;
      const input = els.usersTable.querySelector(`[data-limit="${CSS.escape(email)}"]`);
      saveLimit(email, input ? input.value : 200);
    });
  });
  els.usersTable.querySelectorAll("[data-approve]").forEach(btn => {
    btn.addEventListener("click", () => approveUser(btn.dataset.approve));
  });
}

async function loadJobs() {
  const res = await adminFetch("/api/admin/jobs?limit=100");
  if (!res.ok) return;
  const data = await res.json();
  const jobs = data.jobs || [];
  els.jobsTable.innerHTML = jobs.map(j => `
    <tr>
      <td class="px-3 py-2 text-xs">${esc(j.user_email || "Guest")}</td>
      <td class="px-3 py-2 font-mono text-xs">${esc(j.job_id || "")}</td>
      <td class="px-3 py-2 max-w-[320px] truncate" title="${esc(j.prompt || "")}">${esc(j.prompt || "")}</td>
      <td class="px-3 py-2">${esc(j.status || "")}</td>
      <td class="px-3 py-2">${Number(j.leads_count || 0)}</td>
      <td class="px-3 py-2">
        <button data-job="${esc(j.job_id)}" class="text-blue-700 hover:underline text-xs font-semibold">View Leads</button>
      </td>
    </tr>
  `).join("") || '<tr><td colspan="6" class="px-3 py-4 text-center text-slate-500">No jobs yet.</td></tr>';

  els.jobsTable.querySelectorAll("[data-job]").forEach(btn => {
    btn.addEventListener("click", () => viewJobLeads(btn.dataset.job));
  });
}

async function viewJobLeads(jobId) {
  const res = await adminFetch(`/api/admin/jobs/${encodeURIComponent(jobId)}/leads?limit=500`);
  if (!res.ok) {
    els.jobLeads.textContent = "Failed to load leads.";
    return;
  }
  const data = await res.json();
  const leads = data.leads || [];
  if (els.jobLeadCount) els.jobLeadCount.textContent = `${leads.length} leads`;
  els.jobLeads.innerHTML = leads.map(l => `
    <div class="py-1.5 border-b border-blue-50 grid grid-cols-1 md:grid-cols-3 gap-1">
      <span class="font-semibold text-slate-800">${esc(l.name || "")}</span>
      <span>${esc(l.phone || "")}</span>
      <span class="truncate">${esc((l.emails || []).join(", "))}</span>
    </div>
  `).join("") || "No leads.";
}

function diagCard(label, value, tone = "blue") {
  const tones = {
    blue: "text-blue-900",
    green: "text-emerald-700",
    red: "text-rose-700",
    amber: "text-amber-700"
  };
  return `<div class="rounded-xl border border-blue-100 bg-blue-50/40 p-3">
    <p class="text-[10px] uppercase tracking-wide text-slate-500">${esc(label)}</p>
    <p class="mt-1 font-semibold ${tones[tone] || tones.blue} break-words">${esc(value)}</p>
  </div>`;
}

async function loadDiagnostics() {
  const res = await adminFetch("/api/admin/diagnostics");
  if (!res.ok) return;
  const data = await res.json();
  const cloud = data.cloud || {};
  const env = data.env_flags || {};
  const runtime = data.runtime_store === "supabase" ? "Supabase / Postgres" : "Local SQLite (fallback)";
  const cloudOk = !!cloud.available;
  const tables = cloud.tables || {};
  const tableSummary = Object.entries(tables).map(([name, info]) => `${name}: ${info.count} rows`).join("\n");

  if (els.storageDiagnostics) {
    els.storageDiagnostics.innerHTML = [
      diagCard("Source of truth", runtime, cloudOk ? "green" : "amber"),
      diagCard("Supabase reachable", cloudOk ? "YES" : "NO", cloudOk ? "green" : "red"),
      diagCard("SQLite file", data.exists ? `${Math.round((data.size_bytes || 0) / 1024)} KB` : "Not created", data.exists ? "blue" : "amber"),
      diagCard("SQLite writable", data.writable ? "YES" : "NO", data.writable ? "green" : "red"),
      diagCard("Admin password env", env.admin_password_configured ? "Configured" : "MISSING", env.admin_password_configured ? "green" : "red"),
      diagCard("Supabase key env", env.supabase_key_configured ? "Configured" : "MISSING", env.supabase_key_configured ? "green" : "red"),
      diagCard("LLM key env", env.groq_api_key_configured || env.gemini_api_key_configured ? "Configured" : "MISSING", env.groq_api_key_configured || env.gemini_api_key_configured ? "green" : "red"),
      diagCard("Webshare proxies", data.proxy_pool?.configured ? `${data.proxy_pool.count} active` : "NONE — direct IP", data.proxy_pool?.configured ? "green" : "red"),
      diagCard("Runtime", `PID ${data.runtime?.pid || "?"} · ${data.runtime?.render_detected ? "Render" : "Local"}`, "blue")
    ].join("");
  }
  if (els.cloudTableCounts) {
    els.cloudTableCounts.textContent = tableSummary || "No cloud tables reported.";
    els.cloudTableCounts.classList.toggle("hidden", !cloudOk);
  }
  if (els.diagnosticsNote) {
    const proxyNote = data.proxy_pool?.configured
      ? `Webshare pool: ${(data.proxy_pool.hosts || []).join(", ")}.`
      : "No Webshare proxies configured — scraping uses the direct IP and may hit HTTP 429.";
    els.diagnosticsNote.textContent = `${cloudOk
      ? "Jobs, leads, guest quota and logs are read from Supabase. A Render restart will not erase them."
      : (cloud.error || "Supabase unavailable — only local SQLite is active.")} ${proxyNote}`;
  }
}

async function loadLeadAudit() {
  const res = await adminFetch("/api/admin/lead-audit?limit=30");
  if (!res.ok) return;
  const data = await res.json();
  const jobs = data.jobs || [];
  if (els.leadAuditSummary) {
    els.leadAuditSummary.textContent = `${data.jobs_with_leads || 0} jobs produced leads · ${data.mismatches || 0} mismatches`;
  }
  if (!els.leadAuditTable) return;
  els.leadAuditTable.innerHTML = jobs.map(j => `
    <tr>
      <td class="px-3 py-2 font-mono text-xs">${esc(j.job_id)}</td>
      <td class="px-3 py-2 text-xs">${esc(j.status)}</td>
      <td class="px-3 py-2 text-xs">${Number(j.reported_leads || 0)}</td>
      <td class="px-3 py-2 text-xs font-bold ${Number(j.stored_leads || 0) > 0 ? "text-emerald-700" : "text-rose-700"}">${Number(j.stored_leads || 0)}</td>
      <td class="px-3 py-2 text-xs">${j.lead_match ? '<span class="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 font-bold">Verified</span>' : '<span class="px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 font-bold">Mismatch</span>'}</td>
    </tr>
  `).join("") || '<tr><td colspan="5" class="px-3 py-4 text-center text-slate-500">No jobs yet.</td></tr>';
}

function logTone(level) {
  const value = String(level || "INFO").toUpperCase();
  if (value === "ERROR") return "border-rose-200 bg-rose-50 text-rose-700";
  if (value === "WARN") return "border-amber-200 bg-amber-50 text-amber-700";
  if (value === "SUCCESS") return "border-emerald-200 bg-emerald-50 text-emerald-700";
  if (value === "PLAN" || value === "CONFIG") return "border-blue-200 bg-blue-50 text-blue-700";
  return "border-slate-200 bg-slate-50 text-slate-600";
}

async function loadSystemLogs() {
  let level = activeLogLevel;
  let source = "all";
  if (activeLogLevel === "SCRAPER") {
    level = "ALL";
    source = "scraper";
  }
  const params = new URLSearchParams({ level, source, limit: "200" });
  const search = (els.logSearch?.value || "").trim();
  if (search) params.set("search", search);

  const res = await adminFetch(`/api/admin/system-logs?${params.toString()}`);
  if (!res.ok) return;
  const data = await res.json();
  const logs = data.logs || [];
  const counts = data.level_counts || {};

  if (els.logTabs) {
    els.logTabs.querySelectorAll("[data-count]").forEach(span => {
      const key = span.dataset.count;
      span.textContent = key === "SCRAPER"
        ? logs.filter(l => String(l.source || "").toLowerCase() === "scraper").length
        : (counts[key] || 0);
    });
    els.logTabs.querySelectorAll("[data-log-level]").forEach(btn => {
      const active = btn.dataset.logLevel === activeLogLevel;
      btn.className = `log-tab px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${active ? "bg-blue-600 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`;
    });
  }

  if (els.systemLogs) {
    els.systemLogs.innerHTML = logs.map(l => {
      const meta = l.metadata && typeof l.metadata === "object" ? l.metadata : {};
      const trace = meta.traceback ? `<pre class="mt-1 whitespace-pre-wrap text-[10px] text-rose-500">${esc(String(meta.traceback).slice(0, 700))}</pre>` : "";
      return `<div class="rounded-lg border border-slate-100 px-2.5 py-2 bg-white">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-slate-400">${esc(l.timestamp)}</span>
          <span class="px-1.5 py-0.5 rounded border font-bold ${logTone(l.level)}">${esc(l.level)}</span>
          <span class="text-blue-600">[${esc(l.source || (l.kind === "job" ? "scraper" : "backend"))}]</span>
          ${l.job_id ? `<span class="text-slate-400">${esc(l.job_id)}</span>` : ""}
        </div>
        <div class="mt-1 text-slate-700 break-words">${esc(l.message)}</div>
        ${trace}
      </div>`;
    }).join("") || '<div class="text-slate-500">No logs for this filter.</div>';
  }
  if (els.logFooter) {
    els.logFooter.textContent = `Showing ${logs.length} of ${data.count || 0} matching logs · source: ${data.source || "unknown"}`;
  }
}

function setLogAutoRefresh(enabled) {
  if (logAutoRefreshTimer) {
    clearInterval(logAutoRefreshTimer);
    logAutoRefreshTimer = null;
  }
  if (enabled && adminToken) {
    logAutoRefreshTimer = setInterval(() => loadSystemLogs().catch(() => {}), 15000);
  }
}

async function loadAll() {
  try {
    await Promise.all([
      loadStorage(), loadOverview(), loadPending(), loadUsers(), loadJobs(),
      loadDiagnostics(), loadLeadAudit(), loadSystemLogs()
    ]);
    setLogAutoRefresh(!!els.logAutoRefresh?.checked);
  } catch (err) {
    showLoginError(err.message);
  }
}

if (els.form) {
  els.form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (els.loginBtn && els.loginBtn.disabled) return;
    showLoginError("");
    if (!els.user.value.trim() || !els.pass.value) {
      showLoginError("Enter your admin email and password.");
      return;
    }
    setAdminLoading(true);
    try {
      await adminLogin();
    } catch (err) {
      showLoginError(err.message || "Login failed. Check your connection and try again.");
    } finally {
      setAdminLoading(false);
    }
  });
}

if (els.logoutBtn) els.logoutBtn.addEventListener("click", logoutAdmin);

if (els.diagRefreshBtn) els.diagRefreshBtn.addEventListener("click", () => loadDiagnostics().catch(() => {}));
if (els.logRefreshBtn) els.logRefreshBtn.addEventListener("click", () => loadSystemLogs().catch(() => {}));
if (els.logTabs) {
  els.logTabs.querySelectorAll("[data-log-level]").forEach(btn => {
    btn.addEventListener("click", () => {
      activeLogLevel = btn.dataset.logLevel;
      loadSystemLogs().catch(() => {});
    });
  });
}
if (els.logSearch) {
  let searchTimer = null;
  els.logSearch.addEventListener("input", () => {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => loadSystemLogs().catch(() => {}), 250);
  });
}
if (els.logAutoRefresh) {
  els.logAutoRefresh.addEventListener("change", () => setLogAutoRefresh(els.logAutoRefresh.checked));
}

if (adminToken) {
  els.loginCard.classList.add("hidden");
  els.dashboard.classList.remove("hidden");
  els.status.textContent = "Logged in";
  if (els.logoutBtn) els.logoutBtn.classList.remove("hidden");
  loadAll();
}
