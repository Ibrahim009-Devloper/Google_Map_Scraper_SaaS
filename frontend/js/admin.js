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
  approvedCount: document.getElementById("approvedCount")
};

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

async function loadAll() {
  try {
    await Promise.all([loadStorage(), loadOverview(), loadPending(), loadUsers(), loadJobs()]);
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

if (adminToken) {
  els.loginCard.classList.add("hidden");
  els.dashboard.classList.remove("hidden");
  els.status.textContent = "Logged in";
  if (els.logoutBtn) els.logoutBtn.classList.remove("hidden");
  loadAll();
}
