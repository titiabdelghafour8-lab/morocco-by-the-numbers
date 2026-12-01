// Assistant page: send questions, show answers with their sources. All text goes in with textContent.
"use strict";

const UI = {
  fr: {
    brand: "Morocco by the Numbers",
    title: "Posez une question sur les données publiques du Maroc",
    lead: "Chaque chiffre vient d'un jeu de données de data.gov.ma, cité sous la réponse. Pas de données personnelles, pas de prévisions.",
    examples: "Exemples",
    label: "Votre question",
    placeholder: "Votre question, en français ou en arabe…",
    send: "Envoyer",
    reset: "Nouvelle conversation",
    privacy: "N'écrivez pas d'informations personnelles. Les questions sont traitées par Google Gemini (offre gratuite).",
    thinking: "Recherche dans les données…",
    error: "Le serveur ne répond pas. Réessayez dans un instant.",
  },
  ar: {
    brand: "المغرب بالأرقام",
    title: "اسأل عن البيانات العمومية للمغرب",
    lead: "كل رقم مأخوذ من مجموعة بيانات على data.gov.ma، مذكورة تحت الجواب. لا معطيات شخصية ولا توقعات.",
    examples: "أمثلة",
    label: "سؤالك",
    placeholder: "سؤالك بالعربية أو بالفرنسية…",
    send: "إرسال",
    reset: "محادثة جديدة",
    privacy: "لا تكتب معلومات شخصية. تتم معالجة الأسئلة بواسطة Google Gemini (العرض المجاني).",
    thinking: "جارٍ البحث في البيانات…",
    error: "الخادم لا يستجيب. أعد المحاولة بعد قليل.",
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

function applyLang(lang) {
  uiLang = UI[lang] ? lang : "fr";
  store.set("localStorage", "assistant-lang", uiLang);
  const t = UI[uiLang];
  document.documentElement.lang = uiLang;
  document.documentElement.dir = uiLang === "ar" ? "rtl" : "ltr";
  document.querySelectorAll("[data-i18n]").forEach((n) => { n.textContent = t[n.dataset.i18n]; });
  $("#q").placeholder = t.placeholder;
  document.querySelectorAll(".lang button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === uiLang)));
  renderExamples();
}

function renderExamples() {
  const list = $("#examples");
  list.replaceChildren();
  for (const q of examples[uiLang] || []) {
    const li = el("li");
    const b = el("button", { type: "button", dir: "auto" }, q);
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
  const row = el("span", { class: "thinking", lang: uiLang });
  const dots = el("span", { class: "dots", "aria-hidden": "true" });
  dots.append(el("i"), el("i"), el("i"));
  row.append(dots, el("span", {}, UI[uiLang].thinking));
  bubble.append(row);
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

  if (a.sources.length) {
    const meta = [L.licence];
    if (a.model) meta.push(`${L.model}${a.lang === "fr" ? " : " : ": "}${a.model}`);
    bubble.append(el("p", { class: "meta" }, meta.join(" · ")));
  }
  li.replaceChildren(bubble);
}

function renderError(li, question) {
  const bubble = el("div", { class: "bubble", lang: uiLang });
  bubble.append(el("p", { class: "notice" }, UI[uiLang].error));
  const retry = el("button", { type: "button", class: "ghost" }, "↻");
  retry.setAttribute("aria-label", UI[uiLang].send);
  retry.addEventListener("click", () => { li.remove(); ask(question, { echo: false }); });
  bubble.append(retry);
  li.replaceChildren(bubble);
}

function setBusy(value) {
  busy = value;
  $("#send").disabled = value;
  $("#q").setAttribute("aria-busy", String(value));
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
  q.style.height = `${Math.min(q.scrollHeight, 160)}px`;
}

document.addEventListener("DOMContentLoaded", async () => {
  applyLang(uiLang);
  document.querySelectorAll(".lang button").forEach((b) => b.addEventListener("click", () => applyLang(b.dataset.lang)));
  $("#reset").addEventListener("click", reset);
  $("#ask").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("#q").value;
    $("#q").value = "";
    grow();
    ask(q);
  });
  $("#q").addEventListener("input", grow);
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
