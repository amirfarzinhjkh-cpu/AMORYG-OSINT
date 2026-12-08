const form = document.querySelector("#case-form");
const input = document.querySelector("#username");
const report = document.querySelector("#report");
const subject = document.querySelector("#subject");
const caseId = document.querySelector("#case-id");
const createdAt = document.querySelector("#created-at");
const exportButton = document.querySelector("#export-btn");
const resetButton = document.querySelector("#reset-btn");

function normalizeInput(value) {
  const raw = value.trim();
  if (!raw) throw new Error("شناسه یا لینک را وارد کن.");
  let username = raw;
  try {
    if (/^https?:\/\//i.test(raw)) {
      const url = new URL(raw);
      if (!/(^|\.)instagram\.com$/i.test(url.hostname)) {
        throw new Error("فعلاً فقط لینک دامنه instagram.com پذیرفته می‌شود.");
      }
      username = url.pathname.split("/").filter(Boolean)[0] || "";
    }
  } catch (error) {
    if (error instanceof TypeError) throw new Error("لینک واردشده معتبر نیست.");
    throw error;
  }
  username = username.replace(/^@/, "").replace(/\/$/, "");
  if (!/^[a-zA-Z0-9._]{1,30}$/.test(username)) {
    throw new Error("فرمت شناسه معتبر نیست. فقط حروف، عدد، نقطه و زیرخط.");
  }
  return username;
}

let activeCase = null;
form.addEventListener("submit", (event) => {
  event.preventDefault();
  try {
    const username = normalizeInput(input.value);
    const now = new Date();
    activeCase = {
      product: "AMORYG OSINT",
      schema_version: "0.1",
      case_id: "AMY-" + now.getTime().toString().slice(-6),
      subject: username,
      created_at: now.toISOString(),
      mode: "demo_no_live_collection",
      evidence: [],
      metrics: { sources: 0, verified_observations: 0, confidence: null },
      notice: "This prototype does not fetch Instagram data. No private activity is accessible from a username alone."
    };
    caseId.textContent = activeCase.case_id;
    subject.textContent = "@" + username;
    createdAt.textContent = now.toLocaleString("fa-IR");
    report.classList.remove("hidden");
    report.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    window.alert(error.message);
  }
});

exportButton.addEventListener("click", () => {
  if (!activeCase) return;
  const blob = new Blob([JSON.stringify(activeCase, null, 2)], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = activeCase.case_id.toLowerCase() + ".json";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
});

resetButton.addEventListener("click", () => {
  activeCase = null;
  report.classList.add("hidden");
  input.focus();
});