let adminToken = localStorage.getItem("adminToken") || null;
let sensitiveToken = sessionStorage.getItem("adminSensitiveToken") || null;

function resolveApiBase() {
  const fromRuntime = String(window.LEADPULSE_API_BASE || "").trim().replace(/\/+$/, "");
  if (fromRuntime) return fromRuntime;
  const host = String(window.location.hostname || "").toLowerCase();
  if (
    host === "leadpulse.devs.li" ||
    host === "www.leadpulse.devs.li" ||
    host === "leadpluseharvesterpro.devs.li" ||
    host.endsWith(".pages.dev")
  ) {
    return "https://leadpulse-api.devs.li";
  }
  return "";
}

const API_BASE = resolveApiBase();

function apiUrl(path) {
  if (!path) return API_BASE || "/";
  if (/^https?:\/\//i.test(path)) return path;
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

function sensitiveHeaders(extra = {}) {
  const headers = authHeaders(extra);
  if (sensitiveToken) headers["X-Sensitive-Token"] = sensitiveToken;
  return headers;
}

const els = {
  user: document.getElementById("adminUser"),
  pass: document.getElementById("adminPass"),
  form: document.getElementById("adminLoginForm"),
  authTitle: document.getElementById("adminAuthTitle"),
  authSubtitle: document.getElementById("adminAuthSubtitle"),
  userField: document.getElementById("adminUserField"),
  passLabel: document.getElementById("adminPassLabel"),
  loginBtn: document.getElementById("adminLoginBtn"),
  loginLabel: document.getElementById("adminLoginLabel"),
  loginSpinner: document.getElementById("adminLoginSpinner"),
  logoutBtn: document.getElementById("adminLogoutBtn"),
  msg: document.getElementById("adminLoginMsg"),
  actionBanner: document.getElementById("adminActionBanner"),
  loginCard: document.getElementById("adminLoginCard"),
  dashboard: document.getElementById("adminDashboard"),
  status: document.getElementById("adminStatus"),
  storage: document.getElementById("storageBadge"),
  usersTable: document.getElementById("usersTable"),
  jobsTable: document.getElementById("jobsTable"),
  jobProxyCard: document.getElementById("jobProxyCard"),
  jobProxySummary: document.getElementById("jobProxySummary"),
  jobProxiesTable: document.getElementById("jobProxiesTable"),
  jobLeads: document.getElementById("jobLeads"),
  jobLeadCount: document.getElementById("jobLeadCount"),
  userCount: document.getElementById("userCount"),
  jobCount: document.getElementById("jobCount"),
  leadCount: document.getElementById("leadCount"),
  pendingCount: document.getElementById("pendingCount"),
  approvedCount: document.getElementById("approvedCount"),
  proxyModeBadge: document.getElementById("proxyModeBadge"),
  proxyCheckAllBtn: document.getElementById("proxyCheckAllBtn"),
  proxyReviveBtn: document.getElementById("proxyReviveBtn"),
  proxyClearBtn: document.getElementById("proxyClearBtn"),
  proxyTotalCount: document.getElementById("proxyTotalCount"),
  proxyHealthyCount: document.getElementById("proxyHealthyCount"),
  proxyUntestedCount: document.getElementById("proxyUntestedCount"),
  proxyCooldownCount: document.getElementById("proxyCooldownCount"),
  proxyDownCount: document.getElementById("proxyDownCount"),
  proxyBulkInput: document.getElementById("proxyBulkInput"),
  proxyAddAppendBtn: document.getElementById("proxyAddAppendBtn"),
  proxyAddReplaceBtn: document.getElementById("proxyAddReplaceBtn"),
  proxyAutoCheckToggle: document.getElementById("proxyAutoCheckToggle"),
  proxyStatusFilter: document.getElementById("proxyStatusFilter"),
  proxySearchInput: document.getElementById("proxySearchInput"),
  proxyStatusMsg: document.getElementById("proxyStatusMsg"),
  proxiesTable: document.getElementById("proxiesTable"),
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
  logAutoRefresh: document.getElementById("logAutoRefresh"),
  logLiveDot: document.getElementById("logLiveDot"),
  // Navigation / shell
  sidebar: document.getElementById("adminSidebar"),
  navOverlay: document.getElementById("adminNavOverlay"),
  mobileNavBtn: document.getElementById("mobileNavBtn"),
  mobileNavClose: document.getElementById("mobileNavClose"),
  viewTitle: document.getElementById("adminViewTitle"),
  viewSubtitle: document.getElementById("adminViewSubtitle"),
  navPendingCount: document.getElementById("navPendingCount"),
  navUserCount: document.getElementById("navUserCount"),
  navJobCount: document.getElementById("navJobCount"),
  navProxyCount: document.getElementById("navProxyCount"),
  adminIdentity: document.getElementById("adminIdentity"),
  adminAvatar: document.getElementById("adminAvatar"),
  passToggle: document.getElementById("adminPassToggle"),
  refreshAllBtn: document.getElementById("refreshAllBtn"),
  refreshAllIcon: document.getElementById("refreshAllIcon"),
  lastRefresh: document.getElementById("lastRefresh"),
  recentActivity: document.getElementById("recentActivity"),
  pendingUsersBadge: document.getElementById("pendingUsersBadge"),
  approvalsCount: document.getElementById("approvalsCount"),
  userSearch: document.getElementById("userSearch"),
  usersFooter: document.getElementById("usersFooter"),
  jobSearch: document.getElementById("jobSearch"),
  jobsFooter: document.getElementById("jobsFooter"),
  miniProxyHealthy: document.getElementById("miniProxyHealthy"),
  miniProxyCooldown: document.getElementById("miniProxyCooldown"),
  miniProxyDown: document.getElementById("miniProxyDown"),
  proxyModeMini: document.getElementById("proxyModeMini"),
  miniAuditWithLeads: document.getElementById("miniAuditWithLeads"),
  miniAuditMismatch: document.getElementById("miniAuditMismatch"),
  miniStorage: document.getElementById("miniStorage"),
  miniStorageNote: document.getElementById("miniStorageNote"),
  contentPreviewLink: document.getElementById("contentPreviewLink"),
  toastHost: document.getElementById("toastHost")
};

let activeLogLevel = "ALL";
let logAutoRefreshTimer = null;
let needsAdminSetup = false;
let clearConfirmArmed = false;
let clearConfirmTimer = null;
let bannerTimer = null;
let usersCache = [];
let jobsCache = [];
let logsCache = [];
let refreshing = false;

// --- Section routing -------------------------------------------------------
// Each sidebar entry maps to a <section class="view" data-view-panel="…">.
// The hash (#proxies) is the single source of truth so links/refresh/share work.
const VIEW_META = {
  dashboard: { title: "Dashboard", subtitle: "Live snapshot of accounts, scraping jobs and leads." },
  approvals: { title: "Approvals", subtitle: "Let new customers in — access is granted instantly." },
  users: { title: "Users", subtitle: "Accounts, access status and daily lead limits." },
  jobs: { title: "Jobs & Leads", subtitle: "Every scraper run, its leads and the proxies it used." },
  proxies: { title: "Proxy Pool", subtitle: "Health, rotation and failover for the Webshare pool." },
  quality: { title: "Lead Audit", subtitle: "Reported vs. actually stored leads, per job." },
  logs: { title: "System Logs", subtitle: "Backend, auth, storage and live scraper events." },
  diagnostics: { title: "Diagnostics", subtitle: "Storage backend, secrets and runtime health." },
  content: { title: "Site Content", subtitle: "Pick any page to edit its copy, buttons, and images." },
  sensitive: { title: "Sensitive Controls", subtitle: "Separate-password vault for live quotas, switches, and API keys." }
};

function currentView() {
  const hash = (location.hash || "").replace(/^#/, "");
  return VIEW_META[hash] ? hash : "dashboard";
}

function renderView(view = currentView()) {
  document.querySelectorAll("[data-view-panel]").forEach(panel => {
    panel.classList.toggle("is-active", panel.dataset.viewPanel === view);
  });
  document.querySelectorAll(".admin-nav[data-view]").forEach(link => {
    const active = link.dataset.view === view;
    link.classList.toggle("is-active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  const meta = VIEW_META[view];
  if (els.viewTitle) els.viewTitle.textContent = meta.title;
  if (els.viewSubtitle) els.viewSubtitle.textContent = meta.subtitle;
  document.title = `LeadPulse Admin · ${meta.title}`;
  closeMobileNav();
}

function closeMobileNav() {
  if (!els.sidebar) return;
  els.sidebar.classList.add("-translate-x-full");
  els.sidebar.classList.remove("translate-x-0");
  if (els.navOverlay) els.navOverlay.classList.add("hidden");
  if (els.mobileNavBtn) els.mobileNavBtn.setAttribute("aria-expanded", "false");
}

function openMobileNav() {
  if (!els.sidebar) return;
  els.sidebar.classList.remove("-translate-x-full");
  els.sidebar.classList.add("translate-x-0");
  if (els.navOverlay) els.navOverlay.classList.remove("hidden");
  if (els.mobileNavBtn) els.mobileNavBtn.setAttribute("aria-expanded", "true");
}

// --- HTML helpers ----------------------------------------------------------
function escAttr(value) {
  return esc(value);
}

// Status/pill tones used across tables & cards. Keep in sync with the classes
// scanned by `npm run build:admin` (they live in admin.js and admin.html).
function pill(text, tone = "neutral") {
  const tones = {
    neutral: "border-slate-200 bg-slate-50 text-slate-600",
    slate: "border-slate-200 bg-slate-50 text-slate-600",
    blue: "border-blue-200 bg-blue-50 text-blue-700",
    green: "border-emerald-200 bg-emerald-50 text-emerald-700",
    amber: "border-amber-200 bg-amber-50 text-amber-700",
    red: "border-rose-200 bg-rose-50 text-rose-700",
    indigo: "border-indigo-200 bg-indigo-50 text-indigo-700",
    solid: "border-slate-800 bg-slate-800 text-white"
  };
  return `<span class="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-bold ${tones[tone] || tones.neutral}">${text}</span>`;
}

function jobStatusTone(status) {
  const s = String(status || "").toLowerCase();
  if (/(complete|done|success|finish)/.test(s)) return "green";
  if (/(run|active|progress|scrap|queued)/.test(s)) return "blue";
  if (/(fail|error|cancel|stall)/.test(s)) return "red";
  return "slate";
}

function initials(nameOrEmail) {
  const value = String(nameOrEmail || "?").trim();
  const parts = value.replace(/@.*$/, "").split(/[\s._-]+/).filter(Boolean);
  const letters = parts.slice(0, 2).map(p => p[0]).join("") || "?";
  return esc(letters.toUpperCase());
}

function avatarHtml(nameOrEmail, size = "h-9 w-9") {
  const palette = ["bg-amber-100 text-amber-800", "bg-emerald-100 text-emerald-800", "bg-indigo-100 text-indigo-800", "bg-rose-100 text-rose-800", "bg-sky-100 text-sky-800", "bg-stone-200 text-stone-800"];
  const key = String(nameOrEmail || "").split("").reduce((acc, ch) => acc + ch.charCodeAt(0), 0);
  const tone = palette[key % palette.length];
  return `<span class="grid ${size} shrink-0 place-items-center rounded-full text-xs font-bold ${tone}" aria-hidden="true">${initials(nameOrEmail)}</span>`;
}

function emptyRow(cols, message, icon = "") {
  return `<tr><td colspan="${cols}" class="px-5 py-12 text-center">
    <div class="mx-auto grid h-11 w-11 place-items-center rounded-full border border-hairline bg-cream text-taupe">${icon || '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/></svg>'}</div>
    <p class="mt-3 text-sm font-medium text-ink">${message}</p>
  </td></tr>`;
}

function timeAgo(value) {
  if (!value) return "—";
  const then = new Date(value).getTime();
  if (!Number.isFinite(then)) return String(value);
  const diff = Math.max(0, Date.now() - then);
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return days < 30 ? `${days}d ago` : new Date(then).toLocaleDateString();
}

function formatNumber(n) {
  const value = Number(n || 0);
  return value.toLocaleString("en-US");
}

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

function showActionBanner(message, tone = "info") {
  if (!els.actionBanner) return;
  if (bannerTimer) {
    clearTimeout(bannerTimer);
    bannerTimer = null;
  }
  if (!message) {
    els.actionBanner.classList.add("hidden");
    els.actionBanner.textContent = "";
    return;
  }
  const styles = {
    success: "border-emerald-200 bg-emerald-50 text-emerald-800",
    error: "border-rose-200 bg-rose-50 text-rose-800",
    warn: "border-amber-200 bg-amber-50 text-amber-800",
    info: "border-blue-200 bg-blue-50 text-blue-800"
  };
  els.actionBanner.className = `rounded-xl border px-4 py-2.5 text-xs font-semibold ${styles[tone] || styles.info}`;
  els.actionBanner.textContent = message;
  els.actionBanner.classList.remove("hidden");
  bannerTimer = setTimeout(() => {
    els.actionBanner.classList.add("hidden");
  }, 6000);
  // Keep a small toast trail so the result of an action is never missed
  // when the user has scrolled away from the banner.
  pushToast(message, tone);
}

function pushToast(message, tone = "info") {
  if (!els.toastHost) return;
  const tones = {
    success: "border-l-emerald-500 text-emerald-800",
    error: "border-l-rose-500 text-rose-800",
    warn: "border-l-amber-500 text-amber-800",
    info: "border-l-slate-800 text-slate-800"
  };
  const node = document.createElement("div");
  node.className = `toast rounded-xl border border-slate-200 border-l-4 bg-white px-3.5 py-2.5 text-xs font-medium shadow-lg shadow-slate-900/5 ${tones[tone] || tones.info}`;
  node.setAttribute("role", "status");
  node.textContent = message;
  els.toastHost.appendChild(node);
  setTimeout(() => {
    node.style.transition = "opacity .25s ease, transform .25s ease";
    node.style.opacity = "0";
    node.style.transform = "translateY(6px)";
    setTimeout(() => node.remove(), 260);
  }, tone === "error" ? 7000 : 4500);
  while (els.toastHost.children.length > 4) {
    els.toastHost.firstElementChild?.remove();
  }
}

function setRefreshBusy(busy) {
  refreshing = busy;
  if (els.refreshAllBtn) els.refreshAllBtn.disabled = busy;
  if (els.refreshAllIcon) els.refreshAllIcon.classList.toggle("animate-spin", busy);
}

function stampRefreshed() {
  if (!els.lastRefresh) return;
  els.lastRefresh.textContent = `Updated ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
}

function setAdminLoading(loading) {
  if (els.loginBtn) {
    els.loginBtn.disabled = loading;
    els.loginBtn.setAttribute("aria-busy", loading ? "true" : "false");
  }
  if (els.loginSpinner) els.loginSpinner.classList.toggle("hidden", !loading);
  if (els.loginLabel) {
    if (needsAdminSetup) {
      els.loginLabel.textContent = loading ? "Setting up…" : "Set Admin Password & Continue";
    } else {
      els.loginLabel.textContent = loading ? "Signing in…" : "Sign In";
    }
  }
}

async function checkBootstrapStatus() {
  try {
    const res = await fetch(apiUrl("/api/admin/bootstrap-status"));
    if (!res.ok) return;
    const data = await res.json();
    needsAdminSetup = Boolean(data.needs_setup);
    if (needsAdminSetup) {
      if (els.authTitle) els.authTitle.textContent = "Initial Admin Setup";
      if (els.authSubtitle) {
        els.authSubtitle.textContent = "Create a strong password (min 10 characters) to lock this Admin Console. You can also set ADMIN_PASSWORD in environment Secrets.";
      }
      if (els.user && data.admin_username) {
        els.user.value = data.admin_username;
        els.user.readOnly = true;
        els.user.classList.add("bg-slate-50", "text-slate-500");
      }
      if (els.passLabel) els.passLabel.textContent = "New Admin Password (min 10 chars)";
      if (els.pass) {
        els.pass.placeholder = "Create a strong password";
        els.pass.autocomplete = "new-password";
      }
      if (els.loginLabel) els.loginLabel.textContent = "Set Admin Password & Continue";
    } else {
      if (els.authTitle) els.authTitle.textContent = "Admin sign in";
      if (els.authSubtitle) els.authSubtitle.textContent = "Restricted area. Approvals, proxy pools, and limits are applied instantly.";
      if (els.user) {
        els.user.readOnly = false;
        els.user.classList.remove("bg-slate-50", "text-slate-500");
      }
      if (els.passLabel) els.passLabel.textContent = "Password";
      if (els.pass) {
        els.pass.placeholder = "Admin password";
        els.pass.autocomplete = "current-password";
      }
      if (els.loginLabel) els.loginLabel.textContent = "Sign In";
    }
  } catch {}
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
  checkBootstrapStatus();
}

async function adminFetch(path, options = {}) {
  const res = await fetch(apiUrl(path), {
    ...options,
    headers: authHeaders(options.headers || {})
  });
  if (res.status === 401 || res.status === 403) {
    logoutAdmin();
    throw new Error("Admin session expired. Please sign in again.");
  }
  return res;
}

let admin2faChallengeId = null;

function resetAdmin2faUI() {
  admin2faChallengeId = null;
  const userField = document.getElementById("adminUserField");
  const passField = document.getElementById("adminPassField");
  const wrap = document.getElementById("admin2faWrap");
  const codeEl = document.getElementById("admin2faCode");
  if (userField) userField.classList.remove("hidden");
  if (passField) passField.classList.remove("hidden");
  if (wrap) wrap.classList.add("hidden");
  if (codeEl) codeEl.value = "";
  if (els.loginLabel) els.loginLabel.textContent = needsAdminSetup ? "Set Admin Password" : "Sign In";
}

async function adminLogin() {
  if (admin2faChallengeId) {
    const codeEl = document.getElementById("admin2faCode");
    const code = (codeEl?.value || "").trim();
    if (!/^\d{6}$/.test(code)) throw new Error("Enter the 6-digit verification code from your email.");
    const res = await fetch(apiUrl("/api/admin/login/verify-2fa"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ challenge_id: admin2faChallengeId, code }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Verification failed");
    resetAdmin2faUI();
    adminToken = data.access_token;
    localStorage.setItem("adminToken", adminToken);
    els.pass.value = "";
    els.status.textContent = "Logged in";
    els.loginCard.classList.add("hidden");
    els.dashboard.classList.remove("hidden");
    if (els.logoutBtn) els.logoutBtn.classList.remove("hidden");
    await loadAll();
    return;
  }

  const endpoint = needsAdminSetup ? "/api/admin/bootstrap" : "/api/admin/login";
  const payload = needsAdminSetup
    ? { password: els.pass.value }
    : { username: els.user.value.trim(), password: els.pass.value };

  const res = await fetch(apiUrl(endpoint), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || (needsAdminSetup ? "Setup failed" : "Login failed"));

  if (data.status === "2fa_required" && data.challenge_id) {
    admin2faChallengeId = data.challenge_id;
    const userField = document.getElementById("adminUserField");
    const passField = document.getElementById("adminPassField");
    const wrap = document.getElementById("admin2faWrap");
    const hint = document.getElementById("admin2faHint");
    const codeEl = document.getElementById("admin2faCode");
    if (userField) userField.classList.add("hidden");
    if (passField) passField.classList.add("hidden");
    if (wrap) wrap.classList.remove("hidden");
    if (hint) hint.textContent = `We sent a 6-digit verification code to ${data.masked_email || "your email"}.`;
    if (els.loginLabel) els.loginLabel.textContent = "Verify Code";
    if (codeEl) codeEl.focus();
    return;
  }

  needsAdminSetup = false;
  adminToken = data.access_token;
  localStorage.setItem("adminToken", adminToken);
  els.pass.value = "";
  els.status.textContent = "Logged in";
  els.loginCard.classList.add("hidden");
  els.dashboard.classList.remove("hidden");
  if (els.logoutBtn) els.logoutBtn.classList.remove("hidden");
  await loadAll();
}

function paintStorageBadge(node, connected, tip) {
  if (!node) return;
  node.className = connected
    ? "inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-[11px] font-semibold text-emerald-700"
    : "inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] font-semibold text-amber-800";
  node.title = tip || "";
  node.innerHTML = `<span class="h-1.5 w-1.5 rounded-full ${connected ? "bg-emerald-500" : "bg-amber-500"}"></span>${connected ? "Supabase connected" : "Local fallback"}`;
}

async function loadStorage() {
  try {
    const res = await adminFetch("/api/admin/storage");
    if (!res.ok) return;
    const data = await res.json();
    paintStorageBadge(els.storage, !!data.connected, data.connected ? data.supabase_url : (data.error || "Supabase unreachable. Data is stored in local SQLite."));
    paintStorageBadge(document.getElementById("storageBadgeDesktop"), !!data.connected, data.connected ? data.supabase_url : (data.error || ""));
    if (els.miniStorage) {
      els.miniStorage.textContent = data.connected ? "Supabase / Postgres" : "Local SQLite fallback";
    }
    if (els.miniStorageNote && data.connected) {
      els.miniStorageNote.textContent = "Jobs, leads and logs are safe across restarts.";
    } else if (els.miniStorageNote) {
      els.miniStorageNote.textContent = data.error || "Supabase unreachable — only local SQLite is active.";
    }
  } catch {}
}

async function loadOverview() {
  const res = await adminFetch("/api/admin/overview");
  if (!res.ok) return;
  const data = await res.json();
  if (els.userCount) els.userCount.textContent = formatNumber(data.total_users);
  if (els.jobCount) els.jobCount.textContent = formatNumber(data.total_jobs);
  if (els.leadCount) els.leadCount.textContent = formatNumber(data.total_leads_scraped);
  if (els.pendingCount) els.pendingCount.textContent = formatNumber(data.pending_users);
  if (els.approvedCount) els.approvedCount.textContent = formatNumber(data.approved_users);
  if (els.navPendingCount) els.navPendingCount.textContent = formatNumber(data.pending_users);
  if (els.navUserCount) els.navUserCount.textContent = formatNumber(data.total_users);
  if (els.navJobCount) els.navJobCount.textContent = formatNumber(data.total_jobs);
  if (els.pendingUsersBadge) els.pendingUsersBadge.textContent = formatNumber(data.pending_users);
}

async function loadPending() {
  const res = await adminFetch("/api/admin/pending-users");
  if (!res.ok) return;
  const data = await res.json();
  const pending = data.pending || [];

  // Dashboard side card
  const container = document.getElementById("pendingUsers");
  if (container) {
    container.innerHTML = pending.length ? pending.map(email => `
      <div class="flex items-center justify-between gap-3 rounded-xl border border-hairline px-3 py-2 transition hover:bg-cream/60">
        <div class="flex min-w-0 items-center gap-2.5">
          ${avatarHtml(email, "h-8 w-8")}
          <span class="truncate text-xs font-medium text-ink">${esc(email)}</span>
        </div>
        <button data-approve="${escAttr(email)}" type="button" class="shrink-0 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white transition hover:bg-emerald-700 disabled:opacity-50 cursor-pointer">Approve</button>
      </div>
    `).join("") : `<div class="flex items-center gap-2.5 rounded-xl border border-dashed border-hairline px-3 py-4 text-xs text-taupe">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="text-emerald-600" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>
        You're all caught up — no accounts are waiting.
      </div>`;
    container.querySelectorAll("[data-approve]").forEach(btn => {
      btn.addEventListener("click", () => approveUser(btn.dataset.approve));
    });
  }

  // Full approvals view
  if (els.approvalsCount) els.approvalsCount.textContent = `${pending.length} pending`;
  const list = document.getElementById("approvalsList");
  if (list) {
    list.innerHTML = pending.length ? pending.map(email => `
      <div class="flex items-start justify-between gap-3 rounded-xl border border-hairline bg-cream/40 p-3.5">
        <div class="flex min-w-0 items-start gap-3">
          ${avatarHtml(email, "h-9 w-9")}
          <div class="min-w-0">
            <p class="truncate text-sm font-semibold text-ink">${esc(String(email).split("@")[0])}</p>
            <p class="truncate text-[11px] text-muted">${esc(email)}</p>
            <p class="mt-1 text-[10px] font-semibold uppercase tracking-wider text-accent-amber">Awaiting approval</p>
          </div>
        </div>
        <button data-approve="${escAttr(email)}" type="button" class="shrink-0 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-emerald-700 disabled:opacity-50 cursor-pointer">Approve</button>
      </div>
    `).join("") : `<div class="py-10 text-center">
        <p class="text-sm font-medium text-ink">Nothing to approve right now.</p>
        <p class="mt-1 text-xs text-taupe">New signups will appear here instantly.</p>
      </div>`;
    list.querySelectorAll("[data-approve]").forEach(btn => {
      btn.addEventListener("click", () => approveUser(btn.dataset.approve));
    });
  }
}

async function approveUser(email) {
  const res = await adminFetch("/api/admin/approve", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email })
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    showActionBanner(data.detail || "Approve failed", "error");
    return;
  }
  showActionBanner(`Approved ${email}.`, "success");
  await loadAll();
}

async function saveLimit(email, value) {
  const limit = parseInt(value, 10);
  if (!Number.isFinite(limit) || limit < 1) {
    showActionBanner("Limit must be a positive number.", "warn");
    return;
  }
  const res = await adminFetch(`/api/admin/users/${encodeURIComponent(email)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, daily_limit: limit, approved: true })
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    showActionBanner(data.detail || "Update failed", "error");
    return;
  }
  showActionBanner(`Updated daily limit for ${email} to ${limit}.`, "success");
  await loadAll();
}

async function loadUsers() {
  const res = await adminFetch("/api/admin/users?limit=200");
  if (!res.ok) return;
  const data = await res.json();
  usersCache = data.users || [];
  renderUsers();
}

function renderUsers() {
  if (!els.usersTable) return;
  const q = (els.userSearch?.value || "").trim().toLowerCase();
  const users = q
    ? usersCache.filter(u => `${u.name || ""} ${u.email || ""}`.toLowerCase().includes(q))
    : usersCache;

  els.usersTable.innerHTML = users.map(u => `
    <tr class="transition-colors hover:bg-cream/40">
      <td class="px-5 py-3">
        <div class="flex items-center gap-2.5">
          ${avatarHtml(u.name || u.email)}
          <div class="min-w-0 leading-tight">
            <p class="max-w-[180px] truncate text-sm font-semibold text-ink">${esc(u.name || String(u.email || "").split("@")[0] || "—")}</p>
            <p class="mt-0.5 font-mono text-[10px] text-taupe">#${esc(u.id)}</p>
          </div>
        </div>
      </td>
      <td class="px-3 py-3 text-xs text-muted">${esc(u.email || "—")}</td>
      <td class="px-3 py-3">${u.approved ? pill("Approved", "green") : pill("Pending", "amber")}</td>
      <td class="px-3 py-3">
        <div class="flex items-center gap-2">
          <div class="relative">
            <input data-limit="${escAttr(u.email)}" type="number" min="1" max="1000000" value="${Number(u.daily_limit || 200)}" aria-label="Daily lead limit for ${escAttr(u.email)}"
                   class="tabular w-28 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 pr-10 text-xs text-ink outline-none focus:border-slate-800 focus:ring-4 focus:ring-slate-800/10" />
            <span class="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-[10px] font-medium text-taupe">${Number(u.daily_limit || 200) >= 1000000 ? "∞" : "/day"}</span>
          </div>
          <button data-save="${escAttr(u.email)}" type="button" class="cursor-pointer rounded-lg bg-slate-800 px-2.5 py-1.5 text-[11px] font-bold text-white transition hover:bg-slate-900 disabled:opacity-50">Save</button>
        </div>
      </td>
      <td class="px-5 py-3 text-right">
        ${u.approved ? '<span class="text-[11px] text-taupe">—</span>' : `<button data-approve="${escAttr(u.email)}" type="button" class="cursor-pointer rounded-lg bg-emerald-600 px-2.5 py-1.5 text-[11px] font-bold text-white transition hover:bg-emerald-700 disabled:opacity-50">Approve</button>`}
      </td>
    </tr>
  `).join("") || emptyRow(5, q ? `No users match “${esc(q)}”.` : "No users yet.");

  if (els.usersFooter) {
    els.usersFooter.textContent = `Showing ${users.length} of ${usersCache.length} accounts · ${usersCache.filter(u => !u.approved).length} pending approval`;
  }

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

function renderJobProxyBadges(summary) {
  if (!summary || !summary.total_requests) {
    return '<span class="text-[11px] text-taupe">No telemetry</span>';
  }
  const parts = [];
  if (summary.used_count > 0) {
    parts.push(pill(`${Number(summary.used_count)} used`, "blue"));
  }
  if (summary.blocked_count > 0) {
    parts.push(pill(`${Number(summary.blocked_count)} blocked`, "red"));
  } else if (summary.used_count > 0) {
    parts.push(pill("0 blocked", "green"));
  }
  if (summary.direct_requests > 0) {
    parts.push(pill(`Direct IP (${Number(summary.direct_requests)})`, "amber"));
  }
  return `<div class="flex flex-wrap items-center gap-1">${parts.join("")}</div>`;
}

async function loadJobs() {
  const res = await adminFetch("/api/admin/jobs?limit=100");
  if (!res.ok) return;
  const data = await res.json();
  jobsCache = data.jobs || [];
  renderJobs();
}

function renderJobs() {
  if (!els.jobsTable) return;
  const q = (els.jobSearch?.value || "").trim().toLowerCase();
  const jobs = q
    ? jobsCache.filter(j => `${j.user_email || "guest"} ${j.job_id || ""} ${j.prompt || ""}`.toLowerCase().includes(q))
    : jobsCache;

  els.jobsTable.innerHTML = jobs.map(j => `
    <tr class="transition-colors hover:bg-cream/40">
      <td class="px-5 py-3 text-xs font-medium text-ink">${esc(j.user_email || "Guest")}</td>
      <td class="px-3 py-3 font-mono text-[11px] text-taupe">${esc(j.job_id || "")}</td>
      <td class="max-w-[320px] truncate px-3 py-3 text-xs text-muted" title="${escAttr(j.prompt || "")}">${esc(j.prompt || "—")}</td>
      <td class="px-3 py-3">${pill(esc(j.status || "unknown"), jobStatusTone(j.status))}</td>
      <td class="tabular px-3 py-3 text-right text-sm font-semibold ${Number(j.leads_count || 0) > 0 ? "text-emerald-700" : "text-taupe"}">${formatNumber(j.leads_count)}</td>
      <td class="px-3 py-3">${renderJobProxyBadges(j.proxy_summary)}</td>
      <td class="px-5 py-3 text-right whitespace-nowrap">
        <div class="inline-flex items-center gap-1.5">
          <button data-job="${escAttr(j.job_id)}" type="button" class="cursor-pointer rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-semibold text-ink transition hover:border-slate-800">Leads</button>
          <button data-job-proxies="${escAttr(j.job_id)}" type="button" class="cursor-pointer rounded-lg border border-indigo-200 bg-indigo-50 px-2 py-1 text-[11px] font-semibold text-indigo-700 transition hover:bg-indigo-100">Proxies</button>
        </div>
      </td>
    </tr>
  `).join("") || emptyRow(7, q ? `No jobs match “${esc(q)}”.` : "No jobs yet — start a scrape from the app.");

  if (els.jobsFooter) {
    els.jobsFooter.textContent = `Showing ${jobs.length} of ${jobsCache.length} jobs · ${formatNumber(jobsCache.reduce((sum, j) => sum + Number(j.leads_count || 0), 0))} leads reported`;
  }

  els.jobsTable.querySelectorAll("[data-job]").forEach(btn => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.job;
      viewJobLeads(id);
      viewJobProxies(id, false);
    });
  });
  els.jobsTable.querySelectorAll("[data-job-proxies]").forEach(btn => {
    btn.addEventListener("click", () => viewJobProxies(btn.dataset.jobProxies, true));
  });
}

async function viewJobProxies(jobId, scrollToCard = false) {
  if (!els.jobProxiesTable) return;
  if (els.jobProxySummary) els.jobProxySummary.textContent = `Loading proxy audit for ${jobId}...`;
  try {
    const res = await adminFetch(`/api/admin/jobs/${encodeURIComponent(jobId)}/proxies`);
    if (!res.ok) {
      if (els.jobProxySummary) els.jobProxySummary.textContent = `Failed to load proxy audit for ${jobId}`;
      return;
    }
    const data = await res.json();
    const rows = data.used_proxies || [];
    const s = data.summary || { total_requests: 0, used_count: 0, blocked_count: 0, direct_requests: 0 };
    if (els.jobProxySummary) {
      els.jobProxySummary.textContent = `${jobId} · ${s.used_count || 0} proxies used · ${s.blocked_count || 0} blocked · ${s.total_requests || 0} total reqs${s.direct_requests ? ` · ${s.direct_requests} Direct IP` : ""}`;
    }
    if (!rows.length) {
      els.jobProxiesTable.innerHTML = emptyRow(7, "No proxy telemetry for this run (older job or zero outbound requests).");
    } else {
      els.jobProxiesTable.innerHTML = rows.map(p => `
        <tr class="${p.blocked ? "bg-rose-50/70" : "transition-colors hover:bg-cream/40"}">
          <td class="px-4 py-2.5 font-mono text-[11px] text-ink">${esc(p.label)}</td>
          <td class="px-3 py-2.5">${pill(p.mode === "proxy" ? "Webshare Proxy" : "Direct Server IP", p.mode === "proxy" ? "blue" : "amber")}</td>
          <td class="tabular px-3 py-2.5 text-right font-mono text-[11px] text-muted">${Number(p.requests || 0)}</td>
          <td class="tabular px-3 py-2.5 font-mono text-[11px]">
            <span class="font-semibold text-emerald-700">${Number(p.successes || 0)}</span><span class="text-taupe"> / </span><span class="font-semibold text-rose-700">${Number(p.failures || 0)}</span>
          </td>
          <td class="px-3 py-2.5">${p.blocked ? pill("BLOCKED", "red") : pill("OK", "green")}</td>
          <td class="max-w-[240px] truncate px-3 py-2.5 text-[11px] text-muted" title="${escAttr((p.block_reasons || []).join(" | "))}">${esc((p.block_reasons || []).join(" | ") || "—")}</td>
          <td class="px-4 py-2.5 font-mono text-[10px] text-taupe">${esc(p.last_used_at ? new Date(p.last_used_at).toLocaleTimeString() : "—")}</td>
        </tr>
      `).join("");
    }
    if (scrollToCard && els.jobProxyCard) {
      els.jobProxyCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  } catch (err) {
    if (els.jobProxySummary) els.jobProxySummary.textContent = err.message || "Error loading proxy audit";
  }
}

async function viewJobLeads(jobId) {
  if (els.jobLeadCount) els.jobLeadCount.textContent = `Loading ${jobId}…`;
  const res = await adminFetch(`/api/admin/jobs/${encodeURIComponent(jobId)}/leads?limit=500`);
  if (!res.ok) {
    els.jobLeads.textContent = "Failed to load leads.";
    return;
  }
  const data = await res.json();
  const leads = data.leads || [];
  if (els.jobLeadCount) els.jobLeadCount.textContent = `${formatNumber(leads.length)} leads`;
  els.jobLeads.innerHTML = leads.length ? `
    <div class="sticky -top-3 z-10 mb-1 hidden grid-cols-1 gap-2 bg-card/95 py-2 text-[10px] font-semibold uppercase tracking-wider text-taupe backdrop-blur md:grid md:grid-cols-4">
      <span>Business</span><span>Phone</span><span>Address</span><span>Email</span>
    </div>
    ${leads.map(l => `
      <div class="grid grid-cols-1 gap-1 rounded-lg border-b border-hairline/70 py-2 transition-colors hover:bg-cream/50 md:grid-cols-4 md:gap-2">
        <span class="truncate text-xs font-semibold text-ink">${esc(l.name || "Unnamed")}</span>
        <span class="truncate font-mono text-[11px] text-muted">${esc(l.phone || "—")}</span>
        <span class="truncate text-[11px] text-taupe" title="${escAttr(l.address || "")}">${esc(l.address || l.neighborhood || "—")}</span>
        <span class="truncate font-mono text-[11px] text-emerald-700">${esc((l.emails || []).join(", ") || "—")}</span>
      </div>
    `).join("")}
  ` : `<div class="py-12 text-center">
      <p class="text-sm font-medium text-ink">This job returned no leads.</p>
      <p class="mt-1 text-xs text-taupe">Check the run proxy audit for blocked requests.</p>
    </div>`;
}

function diagCard(label, value, tone = "blue") {
  const tones = {
    blue: "text-slate-800",
    green: "text-emerald-700",
    red: "text-rose-700",
    amber: "text-amber-700"
  };
  const dots = {
    blue: "bg-slate-500",
    green: "bg-emerald-500",
    red: "bg-rose-500",
    amber: "bg-amber-500"
  };
  return `<div class="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5">
    <div class="flex items-center gap-1.5">
      <span class="h-1.5 w-1.5 rounded-full ${dots[tone] || dots.blue}" aria-hidden="true"></span>
      <p class="text-[10px] font-semibold uppercase tracking-wider text-taupe">${esc(label)}</p>
    </div>
    <p class="mt-1.5 break-words text-sm font-semibold ${tones[tone] || tones.blue}">${esc(value)}</p>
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
      diagCard(
        "Webshare proxies",
        data.proxy_pool?.configured
          ? `${data.proxy_pool.count} total · ${data.proxy_pool.healthy ?? 0} healthy (${data.proxy_pool.active_workers ?? 1}w)`
          : "NONE — Server IP fallback",
        data.proxy_pool?.execution_mode === "proxy" ? "green" : "amber"
      ),
      diagCard("Runtime", `PID ${data.runtime?.pid || "?"} · ${data.runtime?.render_detected ? "Render" : "Local"}`, "blue")
    ].join("");
  }
  if (els.cloudTableCounts) {
    els.cloudTableCounts.textContent = tableSummary || "No cloud tables reported.";
    els.cloudTableCounts.classList.toggle("hidden", !cloudOk);
  }
  if (els.diagnosticsNote) {
    const proxyNote = data.proxy_pool?.configured
      ? `Smart Proxy Pool: ${data.proxy_pool.count} proxies configured (${data.proxy_pool.execution_mode === "proxy" ? `Proxy mode · ${data.proxy_pool.active_workers} workers` : "Direct IP fallback active"}).`
      : "No Webshare proxies configured — scraping uses throttled Server Direct IP fallback.";
    els.diagnosticsNote.textContent = `${cloudOk
      ? "Jobs, leads, guest quota and logs are read from Supabase. A Render restart will not erase them."
      : (cloud.error || "Supabase unavailable — only local SQLite is active.")} ${proxyNote}`;
  }
  if (els.miniStorage) {
    els.miniStorage.textContent = runtime;
    if (els.miniStorageNote) els.miniStorageNote.textContent = proxyNote;
  }
}

// --- Smart Webshare Proxy Pool Manager ---
function showProxyStatus(message, tone = "info") {
  if (!els.proxyStatusMsg) return;
  if (!message) {
    els.proxyStatusMsg.classList.add("hidden");
    els.proxyStatusMsg.textContent = "";
    return;
  }
  const styles = {
    success: "bg-emerald-50 border border-emerald-200 text-emerald-800",
    error: "bg-rose-50 border border-rose-200 text-rose-800",
    warn: "bg-amber-50 border border-amber-200 text-amber-800",
    info: "bg-blue-50 border border-blue-200 text-blue-800"
  };
  els.proxyStatusMsg.className = `rounded-xl px-3.5 py-2 text-xs font-medium ${styles[tone] || styles.info}`;
  els.proxyStatusMsg.textContent = message;
  els.proxyStatusMsg.classList.remove("hidden");
}

function proxyStatusBadge(status, cooldownSec) {
  if (status === "healthy") return pill("Healthy", "green");
  if (status === "cooldown") {
    const rem = cooldownSec > 0 ? ` (${cooldownSec}s)` : "";
    return pill(`Cooldown${esc(rem)}`, "amber");
  }
  if (status === "down") return pill("Down", "red");
  return pill("Untested", "slate");
}

function paintProxyMode(node, snapshot) {
  if (!node) return;
  if (snapshot.execution_mode === "proxy") {
    node.textContent = `Proxy mode · ${snapshot.active_workers} workers`;
    node.className = "rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-700";
  } else {
    node.textContent = `Direct IP fallback · ${snapshot.active_workers} workers`;
    node.className = "rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-700";
  }
}

function renderProxies(snapshot) {
  if (!snapshot) return;
  if (els.proxyTotalCount) els.proxyTotalCount.textContent = snapshot.total ?? 0;
  if (els.proxyHealthyCount) els.proxyHealthyCount.textContent = snapshot.healthy ?? 0;
  if (els.proxyUntestedCount) els.proxyUntestedCount.textContent = snapshot.untested ?? 0;
  if (els.proxyCooldownCount) els.proxyCooldownCount.textContent = snapshot.cooldown ?? 0;
  if (els.proxyDownCount) els.proxyDownCount.textContent = snapshot.down ?? 0;
  if (els.navProxyCount) els.navProxyCount.textContent = formatNumber(snapshot.total);
  if (els.miniProxyHealthy) els.miniProxyHealthy.textContent = snapshot.healthy ?? 0;
  if (els.miniProxyCooldown) els.miniProxyCooldown.textContent = snapshot.cooldown ?? 0;
  if (els.miniProxyDown) els.miniProxyDown.textContent = snapshot.down ?? 0;
  paintProxyMode(els.proxyModeBadge, snapshot);
  if (els.proxyModeMini) els.proxyModeMini.textContent = snapshot.execution_mode === "proxy" ? "Proxy mode" : "Direct IP";

  if (!els.proxiesTable) return;
  const rows = snapshot.proxies || [];
  if (!rows.length) {
    els.proxiesTable.innerHTML = emptyRow(8, "No proxies in the pool yet. Paste Webshare proxies above to enable rotation — or leave it empty to scrape from the server IP.");
    return;
  }

  els.proxiesTable.innerHTML = rows.map(p => `
    <tr class="transition-colors hover:bg-cream/40">
      <td class="px-5 py-2.5 font-mono text-[11px] text-ink">${esc(p.label)}</td>
      <td class="px-3 py-2.5">${p.source === "admin" ? pill("Admin CRM", "blue") : pill("Env secret", "slate")}</td>
      <td class="px-3 py-2.5 text-[11px] ${p.has_auth ? "font-semibold text-emerald-700" : "text-muted"}">${p.has_auth ? "Auto-auth" : "IP auth"}</td>
      <td class="px-3 py-2.5">${proxyStatusBadge(p.status, p.cooldown_remaining_sec)}</td>
      <td class="tabular px-3 py-2.5 font-mono text-[11px] text-muted">${p.latency_ms != null ? `${Number(p.latency_ms)} ms` : "—"}</td>
      <td class="tabular px-3 py-2.5 font-mono text-[11px]">
        <span class="font-semibold text-emerald-700">${Number(p.success_count || 0)}</span><span class="text-taupe"> / </span><span class="font-semibold text-rose-700">${Number(p.fail_count || 0)}</span>
      </td>
      <td class="max-w-[200px] truncate px-3 py-2.5 text-[11px] text-taupe" title="${escAttr(p.last_error || "")}">${esc(p.last_error || "—")}</td>
      <td class="px-5 py-2.5 text-right">
        <div class="inline-flex items-center gap-1.5">
          <button data-proxy-check="${escAttr(p.id)}" type="button" class="cursor-pointer rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-semibold text-ink transition hover:border-slate-800">Test</button>
          ${p.source === "admin"
            ? `<button data-proxy-del="${escAttr(p.id)}" type="button" class="cursor-pointer rounded-lg border border-rose-200 bg-rose-50 px-2 py-1 text-[11px] font-semibold text-rose-700 transition hover:bg-rose-100">Remove</button>`
            : '<span class="text-[10px] text-taupe">Env</span>'}
        </div>
      </td>
    </tr>
  `).join("");

  els.proxiesTable.querySelectorAll("[data-proxy-check]").forEach(btn => {
    btn.addEventListener("click", () => checkProxies(btn.dataset.proxyCheck));
  });
  els.proxiesTable.querySelectorAll("[data-proxy-del]").forEach(btn => {
    btn.addEventListener("click", () => removeProxy(btn.dataset.proxyDel));
  });
}

async function loadProxies() {
  try {
    const params = new URLSearchParams({ limit: "250" });
    const status = els.proxyStatusFilter?.value || "all";
    const search = (els.proxySearchInput?.value || "").trim();
    if (status && status !== "all") params.set("status", status);
    if (search) params.set("search", search);
    const res = await adminFetch(`/api/admin/proxies?${params.toString()}`);
    if (!res.ok) return;
    const snapshot = await res.json();
    renderProxies(snapshot);
  } catch {}
}

async function addProxies(mode) {
  const raw = (els.proxyBulkInput?.value || "").trim();
  if (!raw) {
    showProxyStatus("Paste at least one Webshare proxy (ip:port:username:password or http://user:pass@ip:port).", "warn");
    return;
  }
  const autoCheck = els.proxyAutoCheckToggle ? els.proxyAutoCheckToggle.checked : true;
  if (els.proxyAddAppendBtn) els.proxyAddAppendBtn.disabled = true;
  if (els.proxyAddReplaceBtn) els.proxyAddReplaceBtn.disabled = true;
  showProxyStatus(autoCheck ? "Adding proxies & running automatic authentication/health checks..." : "Adding proxies...", "info");

  try {
    const res = await adminFetch("/api/admin/proxies", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ proxies: raw, mode, auto_check: autoCheck })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showProxyStatus(data.detail || "Failed to add proxies.", "error");
      return;
    }
    if (els.proxyBulkInput) els.proxyBulkInput.value = "";
    renderProxies(data.snapshot);
    let summary = `Saved (${mode}): +${data.added} added, ${data.invalid} invalid skipped · Total pool: ${data.total}.`;
    if (data.check_summary) {
      summary += ` Health check: ${data.check_summary.healthy}/${data.check_summary.checked} healthy.`;
    } else if (data.background_check_started) {
      summary += " Large pool detected — background health checks are running now.";
      setTimeout(() => loadProxies().catch(() => {}), 5000);
    }
    showProxyStatus(summary, "success");
    await loadDiagnostics();
  } catch (err) {
    showProxyStatus(err.message || "Error saving proxies.", "error");
  } finally {
    if (els.proxyAddAppendBtn) els.proxyAddAppendBtn.disabled = false;
    if (els.proxyAddReplaceBtn) els.proxyAddReplaceBtn.disabled = false;
  }
}

async function checkProxies(proxyId = null) {
  if (els.proxyCheckAllBtn) els.proxyCheckAllBtn.disabled = true;
  showProxyStatus(proxyId ? "Testing selected proxy..." : "Testing proxy pool health & authentication...", "info");
  try {
    const res = await adminFetch("/api/admin/proxies/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(proxyId ? { proxy_id: proxyId } : {})
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showProxyStatus(data.detail || "Health check failed.", "error");
      return;
    }
    renderProxies(data.snapshot);
    const s = data.summary || { checked: 0, healthy: 0, failed: 0 };
    showProxyStatus(
      `Health check complete: ${s.healthy}/${s.checked} healthy, ${s.failed} down/cooldown.`,
      s.healthy > 0 ? "success" : "warn"
    );
    await loadDiagnostics();
  } catch (err) {
    showProxyStatus(err.message || "Health check error.", "error");
  } finally {
    if (els.proxyCheckAllBtn) els.proxyCheckAllBtn.disabled = false;
  }
}

async function reviveProxies() {
  try {
    const res = await adminFetch("/api/admin/proxies/revive", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showProxyStatus(data.detail || "Revive failed.", "error");
      return;
    }
    renderProxies(data.snapshot);
    showProxyStatus("All proxies reset to Untested and ready for active rotation.", "success");
    await loadDiagnostics();
  } catch (err) {
    showProxyStatus(err.message || "Revive error.", "error");
  }
}

async function removeProxy(proxyId) {
  try {
    const res = await adminFetch(`/api/admin/proxies/${encodeURIComponent(proxyId)}`, { method: "DELETE" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showProxyStatus(data.detail || "Could not remove proxy.", "error");
      return;
    }
    renderProxies(data.snapshot);
    showProxyStatus("Proxy removed from custom pool.", "info");
    await loadDiagnostics();
  } catch (err) {
    showProxyStatus(err.message || "Delete error.", "error");
  }
}

async function clearCustomProxies() {
  if (!clearConfirmArmed) {
    clearConfirmArmed = true;
    if (els.proxyClearBtn) els.proxyClearBtn.textContent = "Confirm Clear?";
    showProxyStatus("Click 'Confirm Clear?' again within 5 seconds to remove all Admin CRM custom proxies.", "warn");
    if (clearConfirmTimer) clearTimeout(clearConfirmTimer);
    clearConfirmTimer = setTimeout(() => {
      clearConfirmArmed = false;
      if (els.proxyClearBtn) els.proxyClearBtn.textContent = "Clear Custom";
    }, 5000);
    return;
  }
  clearConfirmArmed = false;
  if (clearConfirmTimer) clearTimeout(clearConfirmTimer);
  if (els.proxyClearBtn) els.proxyClearBtn.textContent = "Clear Custom";

  try {
    const res = await adminFetch("/api/admin/proxies", { method: "DELETE" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showProxyStatus(data.detail || "Failed to clear proxies.", "error");
      return;
    }
    renderProxies(data.snapshot);
    showProxyStatus(`Cleared ${data.cleared ?? 0} custom proxies.`, "info");
    await loadDiagnostics();
  } catch (err) {
    showProxyStatus(err.message || "Clear failed.", "error");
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
  if (els.miniAuditWithLeads) els.miniAuditWithLeads.textContent = data.jobs_with_leads ?? 0;
  if (els.miniAuditMismatch) els.miniAuditMismatch.textContent = data.mismatches ?? 0;
  if (!els.leadAuditTable) return;
  els.leadAuditTable.innerHTML = jobs.map(j => `
    <tr class="transition-colors hover:bg-cream/40">
      <td class="px-5 py-3 font-mono text-[11px] text-taupe">${esc(j.job_id)}</td>
      <td class="px-3 py-3">${pill(esc(j.status || "unknown"), jobStatusTone(j.status))}</td>
      <td class="tabular px-3 py-3 text-right text-sm text-muted">${Number(j.reported_leads || 0)}</td>
      <td class="tabular px-3 py-3 text-right text-sm font-bold ${Number(j.stored_leads || 0) > 0 ? "text-emerald-700" : "text-rose-700"}">${Number(j.stored_leads || 0)}</td>
      <td class="px-5 py-3">${j.lead_match ? pill("Verified", "green") : pill("Mismatch", "red")}</td>
    </tr>
  `).join("") || emptyRow(5, "No jobs to audit yet.");
}

function logTone(level) {
  const value = String(level || "INFO").toUpperCase();
  if (value === "ERROR") return "border-rose-200 bg-rose-50 text-rose-700";
  if (value === "WARN") return "border-amber-200 bg-amber-50 text-amber-700";
  if (value === "SUCCESS") return "border-emerald-200 bg-emerald-50 text-emerald-700";
  if (value === "PLAN" || value === "CONFIG") return "border-blue-200 bg-blue-50 text-blue-700";
  return "border-slate-200 bg-slate-50 text-slate-600";
}

function logDotTone(level) {
  const value = String(level || "INFO").toUpperCase();
  if (value === "ERROR") return "bg-rose-500";
  if (value === "WARN") return "bg-amber-500";
  if (value === "SUCCESS") return "bg-emerald-500";
  if (value === "PLAN" || value === "CONFIG") return "bg-blue-500";
  return "bg-slate-400";
}

function logRow(l) {
  const meta = l.metadata && typeof l.metadata === "object" ? l.metadata : {};
  const trace = meta.traceback ? `<pre class="mt-1.5 whitespace-pre-wrap rounded-md bg-rose-50 p-2 text-[10px] text-rose-600">${esc(String(meta.traceback).slice(0, 700))}</pre>` : "";
  return `<div class="rounded-lg border border-hairline bg-white px-3 py-2 transition-colors hover:border-slate-300">
    <div class="flex flex-wrap items-center gap-2">
      <span class="h-1.5 w-1.5 shrink-0 rounded-full ${logDotTone(l.level)}" aria-hidden="true"></span>
      <span class="tabular text-[10px] text-taupe">${esc(l.timestamp)}</span>
      <span class="rounded border px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide ${logTone(l.level)}">${esc(l.level)}</span>
      <span class="text-[10px] font-semibold text-blue-600">[${esc(l.source || (l.kind === "job" ? "scraper" : "backend"))}]</span>
      ${l.job_id ? `<span class="text-[10px] text-taupe">${esc(l.job_id)}</span>` : ""}
    </div>
    <div class="mt-1 break-words text-slate-700">${esc(l.message)}</div>
    ${trace}
  </div>`;
}

async function loadRecentActivity() {
  if (!els.recentActivity) return;
  try {
    const params = new URLSearchParams({ level: "ALL", source: "all", limit: "6" });
    const res = await adminFetch(`/api/admin/system-logs?${params.toString()}`);
    if (!res.ok) return;
    const data = await res.json();
    const logs = data.logs || [];
    els.recentActivity.innerHTML = logs.length ? logs.map(l => `
      <div class="flex items-start gap-2 rounded-lg px-1.5 py-1.5">
        <span class="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${logDotTone(l.level)}" aria-hidden="true"></span>
        <div class="min-w-0 flex-1">
          <p class="line-clamp-1 text-slate-700" title="${escAttr(l.message)}">${esc(l.message)}</p>
          <p class="mt-0.5 text-[10px] text-taupe">${esc(l.source || "backend")} · ${timeAgo(l.timestamp)}</p>
        </div>
      </div>
    `).join("") : '<p class="py-6 text-center text-xs text-taupe">No recent events.</p>';
  } catch (_) {}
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
      // Tones live in data attributes so the active pill keeps its colour identity.
      const activeTone = {
        ALL: "border-slate-800 bg-slate-800 text-white",
        ERROR: "border-rose-200 bg-rose-50 text-rose-700",
        WARN: "border-amber-200 bg-amber-50 text-amber-700",
        SUCCESS: "border-emerald-200 bg-emerald-50 text-emerald-700",
        SCRAPER: "border-blue-200 bg-blue-50 text-blue-700"
      };
      btn.className = active
        ? `log-tab cursor-pointer rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${activeTone[btn.dataset.logLevel] || ""}`
        : "log-tab cursor-pointer rounded-lg border border-transparent px-2.5 py-1 text-[11px] font-semibold text-taupe transition hover:bg-cream hover:text-ink";
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  if (els.systemLogs) {
    els.systemLogs.innerHTML = logs.map(logRow).join("") || '<div class="py-10 text-center text-taupe">No logs for this filter.</div>';
  }
  if (els.logFooter) {
    els.logFooter.textContent = `Showing ${logs.length} of ${data.count || 0} matching logs · source: ${data.source || "unknown"}`;
  }
  paintLogLive(!!logAutoRefreshTimer);
}

function paintLogLive(on) {
  if (!els.logLiveDot) return;
  els.logLiveDot.innerHTML = `<span class="h-1.5 w-1.5 rounded-full ${on ? "bg-emerald-500" : "bg-stone-300"}"></span>${on ? "Live · 15s" : "Paused"}`;
  els.logLiveDot.className = `ml-auto inline-flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider ${on ? "text-emerald-700" : "text-taupe"}`;
}

function setLogAutoRefresh(enabled) {
  if (logAutoRefreshTimer) {
    clearInterval(logAutoRefreshTimer);
    logAutoRefreshTimer = null;
  }
  if (enabled && adminToken) {
    logAutoRefreshTimer = setInterval(() => loadSystemLogs().catch(() => {}), 15000);
  }
  if (els.logLiveDot) {
    els.logLiveDot.innerHTML = `<span class="h-1.5 w-1.5 rounded-full ${enabled && adminToken ? "bg-emerald-500" : "bg-stone-300"}"></span>${enabled && adminToken ? "Live · 15s" : "Paused"}`;
    els.logLiveDot.className = `ml-auto inline-flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider ${enabled && adminToken ? "text-emerald-700" : "text-taupe"}`;
  }
}

// --- Content studio (Per-Page Directory + Editor + Image Upload) ----------
const CONTENT_PAGE_META = {
  landing: { title: "Landing Page", route: "/", subtitle: "Hero, metrics strip, problem cards, closing CTA & backdrop image." },
  how: { title: "How It Works", route: "/#how-it-works", subtitle: "Section heading, 3 walkthrough steps & step images." },
  features: { title: "Features Section", route: "/#features", subtitle: "All 5 pinned feature cards: headings, descriptions, bullets & images." },
  pricing: { title: "Pricing Page", route: "/pricing", subtitle: "Plan headlines, Starter / Pro / Premium cards & One-Time offer." },
  about: { title: "About Us & Tool Info", route: "/about", subtitle: "Dedicated About Us page and About This Tool details." },
  contact: { title: "Contact Us", route: "/contact", subtitle: "Contact hero, backdrop image, emails, phone, WhatsApp & address." },
  brand: { title: "Brand, Nav, Footer & Legal", route: "/", subtitle: "Site-wide branding, logo image, navigation, visibility & legal copy." },
};

let activeContentPage = null;
let pendingUploadKey = null;

function siteContentFields() {
  return document.querySelectorAll("[data-site-key]");
}

function resolvePreviewImageUrl(val) {
  const trimmed = String(val || "").trim();
  if (!trimmed) return "";
  if (/^https?:\/\//i.test(trimmed) || trimmed.startsWith("data:image/")) return trimmed;
  if (trimmed.startsWith("/api/assets/")) return apiUrl(trimmed);
  return trimmed;
}

function syncImagePreview(key, val) {
  const img = document.querySelector(`[data-image-preview="${key}"]`);
  if (!img) return;
  const resolved = resolvePreviewImageUrl(val);
  if (resolved) {
    img.src = resolved;
    img.classList.remove("hidden");
  } else {
    img.removeAttribute("src");
    img.classList.add("hidden");
  }
}

function readSiteContentForm() {
  const payload = {};
  siteContentFields().forEach(el => {
    const key = el.dataset.siteKey;
    if (!key) return;
    payload[key] = el.dataset.siteBool ? Boolean(el.checked) : el.value;
  });
  return payload;
}

function writeSiteContentForm(content) {
  siteContentFields().forEach(el => {
    const key = el.dataset.siteKey;
    if (!key) return;
    const value = content[key];
    if (el.dataset.siteBool) {
      el.checked = value !== false;
    } else {
      el.value = value == null ? "" : String(value);
      if (key.endsWith("_image_url") || key.endsWith("_logo_url")) {
        syncImagePreview(key, el.value);
      }
    }
  });
}

function showContentDirectory() {
  activeContentPage = null;
  const dir = document.getElementById("contentPageDirectory");
  const editor = document.getElementById("contentPageEditor");
  if (dir) dir.classList.remove("hidden");
  if (editor) editor.classList.add("hidden");
}

function openContentPage(pageKey) {
  const meta = CONTENT_PAGE_META[pageKey] || CONTENT_PAGE_META.landing;
  activeContentPage = pageKey;
  const dir = document.getElementById("contentPageDirectory");
  const editor = document.getElementById("contentPageEditor");
  if (dir) dir.classList.add("hidden");
  if (editor) editor.classList.remove("hidden");

  const titleEl = document.getElementById("contentEditorTitle");
  const routeEl = document.getElementById("contentEditorRoute");
  const subEl = document.getElementById("contentEditorSubtitle");
  const previewLink = document.getElementById("contentPreviewLink");
  if (titleEl) titleEl.textContent = meta.title;
  if (routeEl) routeEl.textContent = meta.route;
  if (subEl) subEl.textContent = meta.subtitle;
  if (previewLink) previewLink.setAttribute("href", meta.route || "/");

  document.querySelectorAll("[data-content-panel]").forEach(panel => {
    panel.classList.toggle("hidden", panel.dataset.contentPanel !== pageKey);
  });
  const msgEl = document.getElementById("siteContentMsg");
  if (msgEl) msgEl.classList.add("hidden");
}

async function handleCmsImageFileChange(event) {
  const input = event.target;
  const file = input?.files?.[0];
  const targetKey = pendingUploadKey;
  input.value = "";
  pendingUploadKey = null;
  if (!file || !targetKey) return;

  const formData = new FormData();
  formData.append("file", file);
  pushToast("Uploading image...", "info");
  try {
    const res = await fetch(apiUrl("/api/admin/upload-asset"), {
      method: "POST",
      headers: authHeaders(),
      body: formData,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Image upload failed.");
    const field = document.querySelector(`[data-site-key="${targetKey}"]`);
    if (field) {
      field.value = data.url || "";
      syncImagePreview(targetKey, field.value);
    }
    pushToast("Image uploaded. Click 'Save & apply' to publish.", "success");
  } catch (err) {
    pushToast(err.message || "Image upload failed.", "error");
  }
}

function wireContentStudio() {
  document.querySelectorAll("[data-open-page]").forEach(btn => {
    btn.addEventListener("click", () => openContentPage(btn.dataset.openPage));
  });
  const backBtn = document.getElementById("backToPagesBtn");
  if (backBtn) backBtn.addEventListener("click", showContentDirectory);

  const fileInput = document.getElementById("cmsImageFileInput");
  if (fileInput) fileInput.addEventListener("change", handleCmsImageFileChange);

  document.querySelectorAll("[data-upload-for]").forEach(btn => {
    btn.addEventListener("click", () => {
      pendingUploadKey = btn.dataset.uploadFor;
      if (fileInput) fileInput.click();
    });
  });

  document.querySelectorAll("[data-clear-image]").forEach(btn => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.clearImage;
      const field = document.querySelector(`[data-site-key="${key}"]`);
      if (field) {
        field.value = "";
        syncImagePreview(key, "");
      }
    });
  });

  siteContentFields().forEach(el => {
    const key = el.dataset.siteKey || "";
    if (key.endsWith("_image_url") || key.endsWith("_logo_url")) {
      el.addEventListener("input", () => syncImagePreview(key, el.value));
    }
  });

  showContentDirectory();
}

async function loadSiteContentAdmin() {
  const res = await fetch(apiUrl("/api/admin/site-content"), { headers: authHeaders() });
  if (!res.ok) throw new Error("Could not load site content.");
  const content = await res.json();
  writeSiteContentForm(content || {});
  return content;
}

async function saveSiteContentAdmin(resetDefaults = false) {
  const msgEl = document.getElementById("siteContentMsg");
  const showMsg = (text, ok) => {
    if (!msgEl) return;
    msgEl.textContent = text;
    msgEl.className = `mb-4 rounded-xl border px-3.5 py-2.5 text-xs font-semibold ${
      ok ? "border-emerald-200 bg-emerald-50 text-emerald-700" : "border-rose-200 bg-rose-50 text-rose-700"
    }`;
    msgEl.classList.remove("hidden");
  };
  const payload = resetDefaults ? { reset_defaults: true } : readSiteContentForm();
  try {
    const res = await fetch(apiUrl("/api/admin/site-content"), {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Could not save site content.");
    writeSiteContentForm(data || {});
    showMsg(resetDefaults ? "Reset to default content — live now." : "Saved! Your public site is updated immediately.", true);
    pushToast(resetDefaults ? "Site content reset." : "Site content saved.", "success");
  } catch (err) {
    showMsg(err.message || "Save failed.", false);
    pushToast(err.message || "Save failed.", "error");
  }
}

// --- Sensitive Controls Vault (Separate Password Gate) --------------------
let sensitiveVaultConfigured = true;

function updateSensitiveNavBadge(unlocked) {
  const badge = document.getElementById("navSensitiveBadge");
  if (!badge) return;
  badge.textContent = unlocked ? "Open" : "Locked";
}

function showSensitiveLockScreen(configured) {
  sensitiveVaultConfigured = Boolean(configured);
  const lockEl = document.getElementById("sensitiveVaultLock");
  const bodyEl = document.getElementById("sensitiveVaultBody");
  const titleEl = document.getElementById("sensitiveLockTitle");
  const subEl = document.getElementById("sensitiveLockSubtitle");
  const confirmWrap = document.getElementById("sensitiveConfirmWrap");
  const btn = document.getElementById("sensitiveUnlockBtn");
  const msg = document.getElementById("sensitiveLockMsg");
  if (lockEl) lockEl.classList.remove("hidden");
  if (bodyEl) bodyEl.classList.add("hidden");
  if (msg) msg.classList.add("hidden");
  if (titleEl) titleEl.textContent = configured ? "Sensitive Controls Vault" : "Set Sensitive Vault Password";
  if (subEl) {
    subEl.textContent = configured
      ? "Protected by a separate security password. Unlock to manage live quotas, feature switches, maintenance mode, and API keys."
      : "Create a separate password (min 8 characters) to protect sensitive tool controls and API keys. Even admins must enter this password.";
  }
  if (confirmWrap) confirmWrap.classList.toggle("hidden", configured);
  if (btn) btn.textContent = configured ? "Unlock Vault" : "Create Password & Unlock";
  updateSensitiveNavBadge(false);
}

function showSensitiveWorkspace() {
  const lockEl = document.getElementById("sensitiveVaultLock");
  const bodyEl = document.getElementById("sensitiveVaultBody");
  if (lockEl) lockEl.classList.add("hidden");
  if (bodyEl) bodyEl.classList.remove("hidden");
  updateSensitiveNavBadge(true);
}

function writeToolSettingsForm(settings) {
  document.querySelectorAll("[data-tool-key]").forEach(el => {
    const key = el.dataset.toolKey;
    if (!key) return;
    const val = settings[key];
    if (el.dataset.toolBool) {
      el.checked = Boolean(val);
    } else {
      el.value = val == null ? "" : String(val);
    }
  });
}

function readToolSettingsForm() {
  const out = {};
  document.querySelectorAll("[data-tool-key]").forEach(el => {
    const key = el.dataset.toolKey;
    if (!key) return;
    if (el.dataset.toolBool) {
      out[key] = Boolean(el.checked);
    } else if (el.dataset.toolInt) {
      const n = parseInt(el.value, 10);
      if (!Number.isNaN(n)) out[key] = n;
    } else {
      out[key] = el.value;
    }
  });
  return out;
}

function renderSensitiveSecrets(secretsList) {
  const host = document.getElementById("sensitiveSecretsList");
  const tgBadge = document.getElementById("tgTokenStatusBadge");
  const gmailBadge = document.getElementById("gmailAppPwBadge");
  const resendBadge = document.getElementById("resendKeyStatusBadge");
  const stripeSecretBadge = document.getElementById("stripeSecretBadge");
  const stripeWebhookBadge = document.getElementById("stripeWebhookBadge");

  const applyBadge = (el, item) => {
    if (!el || !item) return;
    if (item.configured) {
      el.className = "rounded-full bg-accent-green-bg px-2.5 py-0.5 text-[10px] font-semibold text-accent-green";
      el.textContent = item.encrypted ? `Encrypted ${item.masked}` : `Env ${item.masked}`;
    } else {
      el.className = "rounded-full bg-cream px-2.5 py-0.5 text-[10px] font-semibold text-taupe";
      el.textContent = "Not set";
    }
  };

  if (!host) return;
  host.innerHTML = "";
  const dedicatedKeys = new Set(["TELEGRAM_BOT_TOKEN", "GMAIL_APP_PASSWORD", "RESEND_API_KEY", "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET"]);
  (secretsList || []).forEach(item => {
    if (item.key === "TELEGRAM_BOT_TOKEN") applyBadge(tgBadge, item);
    if (item.key === "GMAIL_APP_PASSWORD") applyBadge(gmailBadge, item);
    if (item.key === "RESEND_API_KEY") applyBadge(resendBadge, item);
    if (item.key === "STRIPE_SECRET_KEY") applyBadge(stripeSecretBadge, item);
    if (item.key === "STRIPE_WEBHOOK_SECRET") applyBadge(stripeWebhookBadge, item);
    if (dedicatedKeys.has(item.key)) return;

    const card = document.createElement("div");
    card.className = "rounded-xl border border-hairline bg-white p-3.5 space-y-2";
    const statusClass = item.configured
      ? "bg-accent-green-bg text-accent-green"
      : "bg-cream text-taupe";
    const statusText = item.configured
      ? `${item.encrypted ? "Encrypted" : item.source} ${item.masked}`
      : "Not set";
    card.innerHTML = `
      <div class="flex flex-wrap items-center justify-between gap-2">
        <code class="font-mono text-[11px] font-semibold text-ink">${esc(item.key)}</code>
        <span class="rounded-full px-2 py-0.5 text-[10px] font-semibold ${statusClass}">${esc(statusText)}</span>
      </div>
      <div class="flex items-center gap-2">
        <input type="password" data-secret-input="${esc(item.key)}" placeholder="Enter new key to update..." autocomplete="new-password"
               class="min-w-0 flex-1 rounded-lg border border-hairline px-2.5 py-1.5 text-xs text-ink outline-none focus:border-ink" />
        <label class="inline-flex cursor-pointer items-center gap-1 text-[11px] text-muted whitespace-nowrap">
          <input type="checkbox" data-secret-clear="${esc(item.key)}" class="h-3.5 w-3.5 accent-rose-600" /> Clear
        </label>
      </div>
    `;
    host.appendChild(card);
  });
}

function setSensitiveTab(tabName) {
  document.querySelectorAll("[data-sensitive-tab]").forEach(btn => {
    btn.classList.toggle("is-active", btn.dataset.sensitiveTab === tabName);
  });
  document.querySelectorAll("[data-sensitive-panel]").forEach(panel => {
    panel.classList.toggle("hidden", panel.dataset.sensitivePanel !== tabName);
  });
}

async function handleTestNotification() {
  const btn = document.getElementById("testNotificationBtn");
  const out = document.getElementById("testNotificationResult");
  if (btn) btn.disabled = true;
  if (out) {
    out.className = "rounded-2xl border border-hairline bg-white p-4 text-xs text-muted";
    out.textContent = "Sending test alerts to Telegram & Resend...";
    out.classList.remove("hidden");
  }
  try {
    const res = await fetch(apiUrl("/api/admin/sensitive/test-notification"), {
      method: "POST",
      headers: sensitiveHeaders(),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Test notification failed.");
    const d = data.delivery || {};
    const lines = [];
    if (!d.telegram_configured) {
      lines.push("Telegram: Not configured (add Bot Token + at least one Chat ID and click Save changes first).");
    } else {
      (d.telegram || []).forEach(r => {
        lines.push(`Telegram (${r.chat_id}): ${r.ok ? "SENT OK" : "FAILED — " + (r.error || "error")}`);
      });
    }
    if (!d.email_configured) {
      lines.push("Resend Email: Not configured (add Resend API Key + Recipient Email and click Save changes first).");
    } else {
      (d.email || []).forEach(r => {
        const toList = Array.isArray(r.to) ? r.to.join(", ") : String(r.to || "");
        lines.push(`Resend Email (${toList}): ${r.ok ? "SENT OK (id: " + (r.id || "ok") + ")" : "FAILED — " + (r.error || "error")}`);
      });
    }
    if (out) {
      out.innerHTML = lines.map(l => `<div class="py-0.5 font-mono text-[11px] ${l.includes("SENT OK") ? "text-emerald-700" : l.includes("FAILED") ? "text-rose-700" : "text-muted"}">${esc(l)}</div>`).join("");
    }
    pushToast("Test notification finished.", "info");
  } catch (err) {
    if (out) {
      out.className = "rounded-2xl border border-rose-200 bg-rose-50 p-4 text-xs font-semibold text-rose-700";
      out.textContent = err.message || "Test failed.";
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

let sensitiveUsersCache = [];

function renderSensitiveUsersTable() {
  const tbody = document.getElementById("sensitiveUsersTable");
  if (!tbody) return;
  const q = (document.getElementById("sensitiveUserSearch")?.value || "").trim().toLowerCase();
  const rows = sensitiveUsersCache.filter(u => {
    if (!q) return true;
    return String(u.email || "").toLowerCase().includes(q) || String(u.name || "").toLowerCase().includes(q);
  });
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="px-4 py-6 text-center text-xs text-taupe">No matching users found.</td></tr>`;
    return;
  }
  tbody.innerHTML = rows.map(u => {
    const email = String(u.email || "");
    const name = String(u.name || email.split("@")[0]);
    const statusBadge = u.approved
      ? `<span class="rounded-full bg-accent-green-bg px-2 py-0.5 text-[10px] font-semibold text-accent-green">Approved</span>`
      : `<span class="rounded-full bg-accent-amber-bg px-2 py-0.5 text-[10px] font-semibold text-accent-amber">Pending</span>`;
    return `
      <tr class="hover:bg-cream/30">
        <td class="px-4 py-3">
          <div class="font-semibold text-ink">${esc(name)}</div>
          <div class="font-mono text-[11px] text-muted">${esc(email)}</div>
        </td>
        <td class="px-4 py-3">${statusBadge}</td>
        <td class="px-4 py-3 font-mono tabular text-ink">${Number(u.daily_limit || 0).toLocaleString()}</td>
        <td class="px-4 py-3 text-right">
          <button type="button" data-delete-user="${esc(email)}"
                  class="cursor-pointer rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-[11px] font-semibold text-rose-700 transition hover:bg-rose-600 hover:text-white">
            Delete user &amp; all data
          </button>
        </td>
      </tr>
    `;
  }).join("");

  tbody.querySelectorAll("[data-delete-user]").forEach(btn => {
    btn.addEventListener("click", () => handleDeleteSensitiveUser(btn.dataset.deleteUser, btn));
  });
}

async function loadSensitiveUsers() {
  const res = await fetch(apiUrl("/api/admin/sensitive/users"), { headers: sensitiveHeaders() });
  if (!res.ok) return;
  const data = await res.json().catch(() => ({}));
  sensitiveUsersCache = Array.isArray(data.users) ? data.users : [];
  renderSensitiveUsersTable();
}

async function handleDeleteSensitiveUser(email, btn) {
  if (!email) return;
  const confirmed = window.confirm(
    `PERMANENT DELETE WARNING\n\nDelete "${email}" and ALL their scrape runs, scraped leads, quotas, sessions, and system logs?\n\nThis cannot be undone.`
  );
  if (!confirmed) return;

  const msgEl = document.getElementById("sensitiveUsersMsg");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Deleting...";
  }
  try {
    const res = await fetch(apiUrl(`/api/admin/sensitive/users/${encodeURIComponent(email)}`), {
      method: "DELETE",
      headers: sensitiveHeaders(),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Could not delete user.");
    const summary = `Deleted ${email} (runs: ${data.jobs_deleted || 0}, leads: ${data.leads_deleted || 0}, logs: ${data.logs_deleted || 0}).`;
    if (msgEl) {
      msgEl.className = "rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-semibold text-emerald-700";
      msgEl.textContent = summary;
      msgEl.classList.remove("hidden");
    }
    pushToast(summary, "success");
    await Promise.allSettled([loadSensitiveUsers(), loadUsers(), loadJobs(), loadSystemLogs(), loadOverview()]);
  } catch (err) {
    if (msgEl) {
      msgEl.className = "rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-semibold text-rose-700";
      msgEl.textContent = err.message || "Delete failed.";
      msgEl.classList.remove("hidden");
    }
    pushToast(err.message || "Delete failed.", "error");
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Delete user & all data";
    }
  }
}

async function loadSensitiveSettings() {
  const res = await fetch(apiUrl("/api/admin/sensitive/settings"), { headers: sensitiveHeaders() });
  if (res.status === 403) {
    sensitiveToken = null;
    sessionStorage.removeItem("adminSensitiveToken");
    await loadSensitiveVaultStatus();
    return;
  }
  if (!res.ok) throw new Error("Could not load sensitive settings.");
  const data = await res.json();
  writeToolSettingsForm(data.settings || {});
  renderSensitiveSecrets(data.secrets || []);
  await loadSensitiveUsers();
}

async function loadSensitiveVaultStatus() {
  const res = await fetch(apiUrl("/api/admin/sensitive/status"), { headers: sensitiveHeaders() });
  if (!res.ok) return;
  const data = await res.json();
  if (data.unlocked) {
    showSensitiveWorkspace();
    await loadSensitiveSettings();
  } else {
    sensitiveToken = null;
    sessionStorage.removeItem("adminSensitiveToken");
    showSensitiveLockScreen(Boolean(data.configured));
  }
}

let sensitive2faChallengeId = null;

function resetSensitive2faUI() {
  sensitive2faChallengeId = null;
  const pwWrap = document.getElementById("sensitivePwWrap");
  const tfaWrap = document.getElementById("sensitive2faWrap");
  const codeEl = document.getElementById("sensitive2faCode");
  const btn = document.getElementById("sensitiveUnlockBtn");
  if (pwWrap) pwWrap.classList.remove("hidden");
  if (tfaWrap) tfaWrap.classList.add("hidden");
  if (codeEl) codeEl.value = "";
  if (btn) btn.textContent = sensitiveVaultConfigured ? "Unlock Vault" : "Create Password & Unlock";
}

async function handleSensitiveUnlockSubmit(event) {
  event.preventDefault();
  const pwInput = document.getElementById("sensitivePasswordInput");
  const confirmInput = document.getElementById("sensitivePasswordConfirm");
  const msgEl = document.getElementById("sensitiveLockMsg");
  const showLockErr = (text) => {
    if (!msgEl) return;
    msgEl.textContent = text;
    msgEl.className = "rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700";
    msgEl.classList.remove("hidden");
  };

  // Step 2: verify 6-digit email OTP
  if (sensitive2faChallengeId) {
    const codeEl = document.getElementById("sensitive2faCode");
    const code = (codeEl?.value || "").trim();
    if (!/^\d{6}$/.test(code)) {
      showLockErr("Please enter the 6-digit verification code.");
      return;
    }
    try {
      const res = await fetch(apiUrl("/api/admin/sensitive/verify-2fa"), {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ challenge_id: sensitive2faChallengeId, code }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Verification failed.");
      resetSensitive2faUI();
      sensitiveToken = data.sensitive_token || null;
      if (sensitiveToken) sessionStorage.setItem("adminSensitiveToken", sensitiveToken);
      showSensitiveWorkspace();
      await loadSensitiveSettings();
      pushToast("Sensitive Vault unlocked (2FA verified).", "success");
    } catch (err) {
      showLockErr(err.message || "2FA verification failed.");
    }
    return;
  }

  const pw = (pwInput?.value || "").trim();
  if (!pw) {
    showLockErr("Please enter the sensitive vault password.");
    return;
  }
  if (!sensitiveVaultConfigured) {
    const confirmPw = (confirmInput?.value || "").trim();
    if (pw.length < 8) {
      showLockErr("Password must be at least 8 characters.");
      return;
    }
    if (pw !== confirmPw) {
      showLockErr("Passwords do not match.");
      return;
    }
  }
  const endpoint = sensitiveVaultConfigured ? "/api/admin/sensitive/unlock" : "/api/admin/sensitive/setup";
  try {
    const res = await fetch(apiUrl(endpoint), {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ password: pw }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Could not unlock vault.");
    if (pwInput) pwInput.value = "";
    if (confirmInput) confirmInput.value = "";

    if (data.status === "2fa_required" && data.challenge_id) {
      sensitive2faChallengeId = data.challenge_id;
      const pwWrap = document.getElementById("sensitivePwWrap");
      const tfaWrap = document.getElementById("sensitive2faWrap");
      const hint = document.getElementById("sensitive2faHint");
      const codeEl = document.getElementById("sensitive2faCode");
      const btn = document.getElementById("sensitiveUnlockBtn");
      if (pwWrap) pwWrap.classList.add("hidden");
      if (tfaWrap) tfaWrap.classList.remove("hidden");
      if (hint) hint.textContent = `We sent a 6-digit verification code to ${data.masked_email || "your email"}.`;
      if (btn) btn.textContent = "Verify Code & Unlock";
      if (msgEl) msgEl.classList.add("hidden");
      if (codeEl) codeEl.focus();
      return;
    }

    sensitiveToken = data.sensitive_token || null;
    if (sensitiveToken) sessionStorage.setItem("adminSensitiveToken", sensitiveToken);
    showSensitiveWorkspace();
    await loadSensitiveSettings();
    pushToast("Sensitive Vault unlocked.", "success");
  } catch (err) {
    showLockErr(err.message || "Unlock failed.");
  }
}

async function lockSensitiveVault() {
  try {
    await fetch(apiUrl("/api/admin/sensitive/lock"), {
      method: "POST",
      headers: sensitiveHeaders(),
    });
  } catch (_) {}
  sensitiveToken = null;
  sessionStorage.removeItem("adminSensitiveToken");
  showSensitiveLockScreen(true);
  pushToast("Sensitive Vault locked.", "info");
}

async function saveSensitiveSettings(resetDefaults = false) {
  const msgEl = document.getElementById("sensitiveSaveMsg");
  const showMsg = (text, ok) => {
    if (!msgEl) return;
    msgEl.textContent = text;
    msgEl.className = `rounded-xl border px-4 py-2.5 text-xs font-semibold ${
      ok ? "border-emerald-200 bg-emerald-50 text-emerald-700" : "border-rose-200 bg-rose-50 text-rose-700"
    }`;
    msgEl.classList.remove("hidden");
  };

  const secretOverrides = {};
  if (!resetDefaults) {
    document.querySelectorAll("[data-secret-input]").forEach(el => {
      const key = el.dataset.secretInput;
      const val = (el.value || "").trim();
      if (val) secretOverrides[key] = val;
    });
    document.querySelectorAll("[data-secret-clear]").forEach(el => {
      if (el.checked) secretOverrides[el.dataset.secretClear] = "__CLEAR__";
    });
  }

  const body = resetDefaults
    ? { reset_defaults: true }
    : { settings: readToolSettingsForm(), secret_overrides: secretOverrides };

  try {
    const res = await fetch(apiUrl("/api/admin/sensitive/settings"), {
      method: "PUT",
      headers: sensitiveHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 403) {
      showSensitiveLockScreen(true);
      throw new Error(data.detail || "Vault session expired. Please unlock again.");
    }
    if (!res.ok) throw new Error(data.detail || "Could not save sensitive settings.");
    writeToolSettingsForm(data.settings || {});
    renderSensitiveSecrets(data.secrets || []);
    showMsg(resetDefaults ? "Sensitive settings reset to defaults." : "Sensitive settings saved & applied live.", true);
    pushToast(resetDefaults ? "Sensitive settings reset." : "Sensitive settings saved.", "success");
  } catch (err) {
    showMsg(err.message || "Save failed.", false);
    pushToast(err.message || "Save failed.", "error");
  }
}

async function handleChangeSensitivePassword(event) {
  event.preventDefault();
  const curEl = document.getElementById("curSensitivePw");
  const newEl = document.getElementById("newSensitivePw");
  const confEl = document.getElementById("confirmNewSensitivePw");
  const msgEl = document.getElementById("changeSensitivePwMsg");
  const showMsg = (text, ok) => {
    if (!msgEl) return;
    msgEl.textContent = text;
    msgEl.className = `rounded-xl border px-3 py-2 text-xs font-semibold ${
      ok ? "border-emerald-200 bg-emerald-50 text-emerald-700" : "border-rose-200 bg-rose-50 text-rose-700"
    }`;
    msgEl.classList.remove("hidden");
  };
  const cur = (curEl?.value || "").trim();
  const next = (newEl?.value || "").trim();
  const conf = (confEl?.value || "").trim();
  if (next.length < 8) {
    showMsg("New password must be at least 8 characters.", false);
    return;
  }
  if (next !== conf) {
    showMsg("New passwords do not match.", false);
    return;
  }
  try {
    const res = await fetch(apiUrl("/api/admin/sensitive/change-password"), {
      method: "POST",
      headers: sensitiveHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ current_password: cur, new_password: next }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Could not update vault password.");
    sensitiveToken = data.sensitive_token || sensitiveToken;
    if (sensitiveToken) sessionStorage.setItem("adminSensitiveToken", sensitiveToken);
    if (curEl) curEl.value = "";
    if (newEl) newEl.value = "";
    if (confEl) confEl.value = "";
    showMsg("Sensitive vault password updated. All other sessions were locked.", true);
    pushToast("Vault password updated.", "success");
  } catch (err) {
    showMsg(err.message || "Password update failed.", false);
  }
}

function wireSensitiveVault() {
  const unlockForm = document.getElementById("sensitiveUnlockForm");
  if (unlockForm) unlockForm.addEventListener("submit", handleSensitiveUnlockSubmit);
  const lockBtn = document.getElementById("lockSensitiveBtn");
  if (lockBtn) lockBtn.addEventListener("click", lockSensitiveVault);
  const saveBtn = document.getElementById("saveSensitiveBtn");
  if (saveBtn) saveBtn.addEventListener("click", () => saveSensitiveSettings(false));
  const resetBtn = document.getElementById("resetSensitiveBtn");
  if (resetBtn) resetBtn.addEventListener("click", () => saveSensitiveSettings(true));
  const pwForm = document.getElementById("changeSensitivePwForm");
  if (pwForm) pwForm.addEventListener("submit", handleChangeSensitivePassword);
  document.querySelectorAll("[data-sensitive-tab]").forEach(btn => {
    btn.addEventListener("click", () => setSensitiveTab(btn.dataset.sensitiveTab));
  });
  const testNotifBtn = document.getElementById("testNotificationBtn");
  if (testNotifBtn) testNotifBtn.addEventListener("click", handleTestNotification);
  const testWelcomeBtn = document.getElementById("testWelcomeEmailBtn");
  if (testWelcomeBtn) {
    testWelcomeBtn.addEventListener("click", async () => {
      testWelcomeBtn.disabled = true;
      pushToast("Sending sample Welcome Email...", "info");
      try {
        const res = await fetch(apiUrl("/api/admin/sensitive/test-welcome-email"), {
          method: "POST",
          headers: sensitiveHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({}),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) throw new Error(data.detail || data?.result?.error || "Could not send welcome email.");
        pushToast(`Sample Welcome Email sent to ${data.to}`, "success");
      } catch (err) {
        pushToast(err.message || "Welcome email failed.", "error");
      } finally {
        testWelcomeBtn.disabled = false;
      }
    });
  }
  const admin2faCancel = document.getElementById("admin2faCancelBtn");
  if (admin2faCancel) admin2faCancel.addEventListener("click", resetAdmin2faUI);
  const sens2faCancel = document.getElementById("sensitive2faCancelBtn");
  if (sens2faCancel) sens2faCancel.addEventListener("click", resetSensitive2faUI);
  const sensUserSearch = document.getElementById("sensitiveUserSearch");
  if (sensUserSearch) sensUserSearch.addEventListener("input", renderSensitiveUsersTable);
  const refreshSensUsers = document.getElementById("refreshSensitiveUsersBtn");
  if (refreshSensUsers) refreshSensUsers.addEventListener("click", () => loadSensitiveUsers().catch(() => {}));
  setSensitiveTab("system");
}

async function loadAll() {
  setRefreshBusy(true);
  try {
    // Each loader handles its own errors so one failing endpoint (e.g. an old
    // backend without /diagnostics) can never blank the rest of the console.
    const results = await Promise.allSettled([
      loadStorage(), loadOverview(), loadPending(), loadUsers(), loadJobs(),
      loadProxies(), loadDiagnostics(), loadLeadAudit(), loadSystemLogs(),
      loadRecentActivity(), loadSiteContentAdmin(), loadSensitiveVaultStatus()
    ]);
    const failed = results.filter(r => r.status === "rejected");
    if (failed.length) {
      const first = failed[0].reason;
      showActionBanner(first?.message || "Some panels failed to load. Try refreshing.", "warn");
    }
    stampRefreshed();
    setLogAutoRefresh(!!els.logAutoRefresh?.checked);
  } finally {
    setRefreshBusy(false);
  }
}

// --- Session / shell wiring ------------------------------------------------
function showDashboard() {
  if (els.loginCard) els.loginCard.classList.add("hidden");
  if (els.dashboard) els.dashboard.classList.remove("hidden");
  if (els.status) els.status.textContent = "Session active";
  if (els.logoutBtn) els.logoutBtn.classList.remove("hidden");
  const identity = (els.user?.value || "").trim() || localStorage.getItem("adminIdentity") || "Administrator";
  localStorage.setItem("adminIdentity", identity);
  if (els.adminIdentity) els.adminIdentity.textContent = identity;
  if (els.adminAvatar) els.adminAvatar.textContent = initials(identity);
  renderView();
}

function showLogin() {
  if (els.dashboard) els.dashboard.classList.add("hidden");
  if (els.loginCard) els.loginCard.classList.remove("hidden");
  document.title = "LeadPulse — Admin Console";
}

function wireShell() {
  if (els.mobileNavBtn) els.mobileNavBtn.addEventListener("click", openMobileNav);
  if (els.mobileNavClose) els.mobileNavClose.addEventListener("click", closeMobileNav);
  if (els.navOverlay) els.navOverlay.addEventListener("click", closeMobileNav);
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") closeMobileNav();
  });

  // Sidebar links drive the hash; renderView() follows the hashchange event.
  document.querySelectorAll(".admin-nav[data-view]").forEach(link => {
    link.addEventListener("click", () => {
      const view = link.dataset.view;
      if (location.hash !== `#${view}`) {
        location.hash = view;
      } else {
        renderView(view);
      }
      closeMobileNav();
    });
  });
  window.addEventListener("hashchange", () => renderView());

  if (els.passToggle && els.pass) {
    els.passToggle.addEventListener("click", () => {
      const show = els.pass.type === "password";
      els.pass.type = show ? "text" : "password";
      els.passToggle.setAttribute("aria-pressed", show ? "true" : "false");
      els.passToggle.setAttribute("aria-label", show ? "Hide password" : "Show password");
      els.pass.focus();
    });
  }

  if (els.refreshAllBtn) {
    els.refreshAllBtn.addEventListener("click", () => {
      if (refreshing) return;
      loadAll().then(() => pushToast("Console refreshed.", "success"));
    });
  }

  if (els.userSearch) els.userSearch.addEventListener("input", renderUsers);
  if (els.jobSearch) els.jobSearch.addEventListener("input", renderJobs);

  wireContentStudio();
  wireSensitiveVault();

  // Browser back/forward out of the console shouldn't leave stale tokens.
  window.addEventListener("storage", e => {
    if (e.key === "adminToken" && !e.newValue && adminToken) logoutAdmin();
  });
}

if (els.form) {
  els.form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (els.loginBtn && els.loginBtn.disabled) return;
    showLoginError("");
    if (needsAdminSetup) {
      if (!els.pass.value || els.pass.value.length < 10) {
        showLoginError("Initial admin password must be at least 10 characters.");
        return;
      }
    } else if (!els.user.value.trim() || !els.pass.value) {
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

if (els.proxyAddAppendBtn) els.proxyAddAppendBtn.addEventListener("click", () => addProxies("append"));
if (els.proxyAddReplaceBtn) els.proxyAddReplaceBtn.addEventListener("click", () => addProxies("replace"));
if (els.proxyCheckAllBtn) els.proxyCheckAllBtn.addEventListener("click", () => checkProxies(null));
if (els.proxyReviveBtn) els.proxyReviveBtn.addEventListener("click", () => reviveProxies());
if (els.proxyClearBtn) els.proxyClearBtn.addEventListener("click", () => clearCustomProxies());
if (els.proxyStatusFilter) els.proxyStatusFilter.addEventListener("change", () => loadProxies());
if (els.proxySearchInput) {
  let proxySearchTimer = null;
  els.proxySearchInput.addEventListener("input", () => {
    if (proxySearchTimer) clearTimeout(proxySearchTimer);
    proxySearchTimer = setTimeout(() => loadProxies(), 250);
  });
}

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
const saveSiteContentBtn = document.getElementById("saveSiteContentBtn");
const resetSiteContentBtn = document.getElementById("resetSiteContentBtn");
if (saveSiteContentBtn) saveSiteContentBtn.addEventListener("click", () => saveSiteContentAdmin(false));
if (resetSiteContentBtn) resetSiteContentBtn.addEventListener("click", () => saveSiteContentAdmin(true));

// admin.js is a classic (non-deferred) script, so only listen here — the DOM
// may not be parsed yet when this file runs. All binding happens once the
// document is ready.
function boot() {
  wireShell();
  renderView();
  if (adminToken) {
    showDashboard();
    loadAll();
  } else {
    showLogin();
    checkBootstrapStatus();
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot, {once: true});
} else {
  boot();
}
