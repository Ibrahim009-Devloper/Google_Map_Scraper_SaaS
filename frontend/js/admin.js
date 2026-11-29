let adminToken = localStorage.getItem("adminToken") || null;

const els = {
  user: document.getElementById("adminUser"),
  pass: document.getElementById("adminPass"),
  loginBtn: document.getElementById("adminLoginBtn"),
  msg: document.getElementById("adminLoginMsg"),
  loginCard: document.getElementById("adminLoginCard"),
  dashboard: document.getElementById("adminDashboard"),
  status: document.getElementById("adminStatus"),
  usersTable: document.getElementById("usersTable"),
  jobsTable: document.getElementById("jobsTable"),
  jobLeads: document.getElementById("jobLeads"),
  userCount: document.getElementById("userCount"),
  jobCount: document.getElementById("jobCount"),
  leadCount: document.getElementById("leadCount")
};

function authHeaders() {
  return adminToken ? { "Authorization": `Bearer ${adminToken}` } : {};
}

async function adminLogin() {
  const res = await fetch("/api/admin/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: els.user.value, password: els.pass.value })
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Login failed");
  adminToken = data.access_token;
  localStorage.setItem("adminToken", adminToken);
  els.status.textContent = "Logged in";
  els.loginCard.classList.add("hidden");
  els.dashboard.classList.remove("hidden");
  await loadAll();
}

async function loadUsers() {
  const res = await fetch("/api/admin/users?limit=200", { headers: authHeaders() });
  if (!res.ok) return;
  const data = await res.json();
  const users = data.users || [];
  els.userCount.textContent = users.length;
  els.usersTable.innerHTML = users.map(u => `
    <tr>
      <td class="px-3 py-2">${u.email || u.id || ""}</td>
      <td class="px-3 py-2">${u.role || "user"}</td>
      <td class="px-3 py-2">${u.plan?.name || u.plan_id || "default"}</td>
    </tr>
  `).join("");
}

async function loadJobs() {
  const res = await fetch("/api/admin/jobs?limit=100", { headers: authHeaders() });
  if (!res.ok) return;
  const data = await res.json();
  const jobs = data.jobs || [];
  els.jobCount.textContent = jobs.length;
  els.jobsTable.innerHTML = jobs.map(j => `
    <tr>
      <td class="px-3 py-2 text-xs">${j.id || ""}</td>
      <td class="px-3 py-2">${j.prompt || ""}</td>
      <td class="px-3 py-2">${j.status || ""}</td>
      <td class="px-3 py-2">${j.leads_scraped || j.leads_count || 0}</td>
      <td class="px-3 py-2"><button onclick="viewJobLeads('${j.id}')" class="text-blue-700 hover:underline text-xs">View Leads</button></td>
    </tr>
  `).join("");
}

async function viewJobLeads(jobId) {
  const res = await fetch(`/api/admin/jobs/${jobId}/leads?limit=100`, { headers: authHeaders() });
  if (!res.ok) { els.jobLeads.textContent = "Failed to load leads."; return; }
  const data = await res.json();
  const leads = data.leads || [];
  els.leadCount.textContent = leads.length;
  els.jobLeads.innerHTML = leads.slice(0, 20).map(l => `<div class="py-1 border-b border-blue-50">${l.name || ""} — ${l.phone || ""} — ${(l.emails||[]).join(", ")}</div>`).join("") || "No leads.";
}

async function loadAll() {
  await loadUsers();
  await loadJobs();
}

if (els.loginBtn) {
  els.loginBtn.addEventListener("click", async () => {
    try {
      await adminLogin();
    } catch (err) {
      els.msg.textContent = err.message;
    }
  });
}

if (adminToken) {
  els.loginCard.classList.add("hidden");
  els.dashboard.classList.remove("hidden");
  els.status.textContent = "Logged in";
  loadAll();
}