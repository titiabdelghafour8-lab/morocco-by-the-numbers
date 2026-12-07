// Assistant page: send questions, show answers with their sources. All text goes in with textContent.
"use strict";

const UI = {
  fr: {
    brand: "Morocco by the Numbers",
    sub: "Assistant",
    skip: "Aller à la question",
    eyebrow: "Données ouvertes · data.gov.ma",
    p1: "Sources citées",
    p2: "Chiffres vérifiés",
    p3: "Aucune donnée personnelle",
    title: "Posez une question sur les données publiques du Maroc",
    lead: "Chaque chiffre vient d'un jeu de données de data.gov.ma, cité sous la réponse. Pas de données personnelles, pas de prévisions.",
    examples: "Exemples",
    label: "Votre question",
    placeholder: "Votre question, en français ou en arabe…",
    send: "Envoyer",
    reset: "Nouvelle conversation",
    privacy: "N'écrivez pas d'informations personnelles. Les questions sont traitées par Google Gemini (offre gratuite).",
    thinking: "Recherche dans les données…",
    slow: "Les modèles gratuits sont parfois lents : cela peut prendre jusqu'à une minute.",
    error: "Le serveur ne répond pas. Réessayez dans un instant.",
    retry: "Réessayer",
    copy: "Copier",
    copied: "Copié",
    count: (n) => `${n} / 500`,
  },
  ar: {
    brand: "المغرب بالأرقام",
    sub: "المساعد",
    skip: "انتقل إلى السؤال",
    eyebrow: "بيانات مفتوحة · data.gov.ma",
    p1: "مصادر مذكورة",
    p2: "أرقام متحقق منها",
    p3: "لا معطيات شخصية",
    title: "اسأل عن البيانات العمومية للمغرب",
    lead: "كل رقم مأخوذ من مجموعة بيانات على data.gov.ma، مذكورة تحت الجواب. لا معطيات شخصية ولا توقعات.",
    examples: "أمثلة",
    label: "سؤالك",
    placeholder: "سؤالك بالعربية أو بالفرنسية…",
    send: "إرسال",
    reset: "محادثة جديدة",
    privacy: "لا تكتب معلومات شخصية. تتم معالجة الأسئلة بواسطة Google Gemini (العرض المجاني).",
    thinking: "جارٍ البحث في البيانات…",
    slow: "النماذج المجانية بطيئة أحيانًا: قد يستغرق الأمر دقيقة.",
    error: "الخادم لا يستجيب. أعد المحاولة بعد قليل.",
    retry: "أعد المحاولة",
    copy: "نسخ",
    copied: "تم النسخ",
    count: (n) => `${n} / 500`,
  },
};

// Labels inside an answer follow the answer's language, not the page's.
const ANSWER = {
  fr: { sources: "Sources", caveats: "À savoir", licence: "Données : data.gov.ma, licence ODbL.", saved: "Réponse enregistrée", model: "Modèle" },
  ar: { sources: "المصادر", caveats: "ملاحظات", licence: "البيانات: data.gov.ma، رخصة ODbL.", saved: "جواب محفوظ", model: "النموذج" },
  en: { sources: "Sources", caveats: "Good to know", licence: "Data: data.gov.ma, ODbL licence.", saved: "Saved answer", model: "Model" },
};

const $ = (sel) => document.querySelector(sel);
const store = {
  get(area, key) { try { return window[area].getItem(key); } catch { return null; } },
  set(area, key, value) { try { window[area].setItem(key, value); } catch { /* private mode: fine */ } },
  del(area, key) { try { window[area].removeItem(key); } catch { /* fine */ } },
};

let uiLang = store.get("localStorage", "assistant-lang") || ((navigator.language || "").startsWith("ar") ? "ar" : "fr");
let session = store.get("sessionStorage", "assistant-session");
let examples = { fr: [], ar: [] };
let busy = false;

function el(tag, attrs = {}, text) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v === true ? "" : v);
  }
  if (text !== undefined) node.textContent = text;
  return node;
}

const ICONS = {
  arrow: "M5 12h14M13 6l6 6-6 6",
  copy: "M9 9h10v10H9zM5 15V5h10",
  check: "M5 12.5l4.5 4.5L19 7.5",
  retry: "M4 12a8 8 0 1 0 2.4-5.7M4 4v4h4",
};
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

function applyLang(lang) {
  uiLang = UI[lang] ? lang : "fr";
  store.set("localStorage", "assistant-lang", uiLang);
  const t = UI[uiLang];
  document.documentElement.lang = uiLang;
  document.documentElement.dir = uiLang === "ar" ? "rtl" : "ltr";
  document.querySelectorAll("[data-i18n]").forEach((n) => { n.textContent = t[n.dataset.i18n]; });
  updateCount();
  $("#q").placeholder = t.placeholder;
  document.querySelectorAll(".lang button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === uiLang)));
  renderExamples();
}

function renderExamples() {
  const list = $("#examples");
  list.replaceChildren();
  for (const q of examples[uiLang] || []) {
    const li = el("li");
    const b = el("button", { type: "button", dir: "auto" });
    b.append(el("span", {}, q), icon("arrow"));
    b.addEventListener("click", () => ask(q));
    li.append(b);
    list.append(li);
  }
}

function scrollTo(node) {
  node.scrollIntoView({ block: "start", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

function addUser(text) {
  const li = el("li", { class: "msg user" });
  li.append(el("div", { class: "bubble", dir: "auto" }, text));
  $("#log").append(li);
  return li;
}

function addThinking() {
  const li = el("li", { class: "msg bot" });
  const bubble = el("div", { class: "bubble" });
  const box = el("div", { class: "thinking", lang: uiLang, role: "status" });
  const row = el("span", { class: "thinking-row" });
  const dots = el("span", { class: "dots", "aria-hidden": "true" });
  dots.append(el("i"), el("i"), el("i"));
  row.append(dots, el("span", {}, UI[uiLang].thinking));
  box.append(row);
  bubble.append(box);
  const lang = uiLang;
  li.slowTimer = setTimeout(() => { if (box.isConnected) box.append(el("small", {}, UI[lang].slow)); }, 9000);
  li.append(bubble);
  $("#log").append(li);
  return li;
}

function hostOf(url) {
  try { return new URL(url).host; } catch { return ""; }
}

function renderAnswer(li, a) {
  const L = ANSWER[a.lang] || ANSWER.fr;
  const bubble = el("div", { class: "bubble", lang: a.lang, dir: a.dir });
  if (a.refused) li.classList.add("refused");

  const body = el("div", { class: "answer" });
  for (const para of a.text.split(/\n{2,}/)) {
    if (para.trim()) body.append(el("p", {}, para.trim()));
  }
  bubble.append(body);

  if (a.notice) bubble.append(el("p", { class: a.cached ? "notice saved" : "notice" }, a.notice));

  if (a.sources.length) {
    const sec = el("section", { class: "sources" });
    sec.append(el("h2", {}, L.sources));
    const cards = el("ul", { class: "cards" });
    for (const s of a.sources) {
      const card = el("li", { class: "card" });
      card.append(
        el("a", { href: s.url, target: "_blank", rel: "noopener noreferrer", dir: "auto" }, s.title),
        el("span", { class: "org", dir: "auto" }, s.org),
        el("span", { class: "host" }, hostOf(s.url)),
      );
      cards.append(card);
    }
    sec.append(cards);
    bubble.append(sec);
  }

  if (a.caveats.length) {
    const det = el("details", { class: "caveats" });
    det.append(el("summary", {}, `${L.caveats} (${a.caveats.length})`));
    const ul = el("ul");
    for (const c of a.caveats) ul.append(el("li", { lang: c.lang }, c.text));
    det.append(ul);
    bubble.append(det);
  }

  const foot = el("div", { class: "foot" });
  if (a.sources.length) {
    const meta = [L.licence];
    if (a.model) meta.push(`${L.model}${a.lang === "fr" ? " : " : ": "}${a.model}`);
    foot.append(el("p", { class: "meta" }, meta.join(" · ")));
  } else {
    foot.append(el("span"));
  }
  if (!a.refused) foot.append(copyButton(a));
  bubble.append(foot);
  clearTimeout(li.slowTimer);
  li.replaceChildren(bubble);
}

function copyButton(a) {
  const t = UI[a.lang] || UI[uiLang];
  const b = el("button", { type: "button", class: "tool" });
  const label = el("span", {}, t.copy);
  b.append(icon("copy"), label);
  b.addEventListener("click", async () => {
    const lines = [a.text.trim()];
    if (a.sources.length) lines.push("", ...a.sources.map((s, i) => `[${i + 1}] ${s.title} (${s.org}) ${s.url}`));
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      b.classList.add("done");
      b.firstChild.replaceWith(icon("check"));
      label.textContent = t.copied;
      setTimeout(() => { b.classList.remove("done"); b.firstChild.replaceWith(icon("copy")); label.textContent = t.copy; }, 1800);
    } catch { /* clipboard blocked: nothing to do */ }
  });
  return b;
}

function renderError(li, question) {
  clearTimeout(li.slowTimer);
  const bubble = el("div", { class: "bubble", lang: uiLang });
  bubble.append(el("p", { class: "notice" }, UI[uiLang].error));
  const retry = el("button", { type: "button", class: "ghost retry" });
  retry.append(icon("retry"), el("span", {}, UI[uiLang].retry));
  retry.addEventListener("click", () => { li.remove(); ask(question, { echo: false }); });
  bubble.append(retry);
  li.replaceChildren(bubble);
}

function setBusy(value) {
  busy = value;
  $("#send").setAttribute("aria-busy", String(value));
  $("#q").setAttribute("aria-busy", String(value));
  updateCount();
}

function updateCount() {
  const n = $("#q").value.length;
  $("#send").disabled = busy || !$("#q").value.trim();
  const c = $("#count");
  c.hidden = n < 400;
  c.textContent = UI[uiLang].count(n);
  c.classList.toggle("near", n >= 480);
}

async function ask(question, { echo = true } = {}) {
  const q = question.trim();
  if (!q || busy) return;
  setBusy(true);
  $("#intro").hidden = true;
  $("#reset").hidden = false;
  if (echo) addUser(q);
  const pending = addThinking();
  scrollTo(pending);
  try {
    const r = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q, session }),
    });
    if (!r.ok && r.status !== 429) throw new Error(String(r.status)); // 429: a polite "wait a minute" answer
    const a = await r.json();
    if (a.session) session = a.session;
    store.set("sessionStorage", "assistant-session", session);
    renderAnswer(pending, a);
    scrollTo(pending);
  } catch {
    renderError(pending, q);
  } finally {
    setBusy(false);
    $("#q").focus();
  }
}

async function reset() {
  if (session) {
    fetch("/api/reset", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session }) }).catch(() => {});
  }
  $("#log").replaceChildren();
  $("#intro").hidden = false;
  $("#reset").hidden = true;
  $("#q").focus();
}

function grow() {
  const q = $("#q");
  q.style.height = "auto";
  q.style.height = `${Math.min(q.scrollHeight, 168)}px`;
  updateCount();
}

document.addEventListener("DOMContentLoaded", async () => {
  applyLang(uiLang);
  document.querySelectorAll(".lang button").forEach((b) => b.addEventListener("click", () => applyLang(b.dataset.lang)));
  $("#reset").addEventListener("click", reset);
  $("#ask").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("#q").value;
    if (busy || !q.trim()) return; // keep the text while an answer is on its way
    $("#q").value = "";
    grow();
    ask(q);
  });
  $("#q").addEventListener("input", grow);
  document.addEventListener("keydown", (e) => {
    const typing = e.target.closest && e.target.closest("textarea, input, [contenteditable]");
    if (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); $("#q").focus(); }
  });
  $("#q").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      $("#ask").requestSubmit();
    }
  });
  try {
    const r = await fetch("/api/examples");
    if (r.ok) examples = await r.json();
  } catch { /* no examples: the page still works */ }
  renderExamples();
});
