"use strict";
const L = {
  zh: {title: "网速监控", ph: "密码", btn: "登录", wrong: "密码不对", many: "尝试次数太多，请 15 分钟后再试", net: "连不上服务器"},
  ja: {title: "ネット速度モニター", ph: "パスワード", btn: "ログイン", wrong: "パスワードが違います", many: "試行回数が多すぎます。15 分後にもう一度お試しください", net: "サーバーに接続できません"},
  en: {title: "NetSpeed", ph: "Password", btn: "Sign in", wrong: "Wrong password", many: "Too many attempts. Try again in 15 minutes", net: "Can't reach the server"},
};
const saved = localStorage.getItem("lang");
const nav = (navigator.language || "en").slice(0, 2);
const lang = L[saved] ? saved : L[nav] ? nav : "en";
const t = L[lang];
document.querySelectorAll("#lang button").forEach((b) => {
  b.setAttribute("aria-pressed", String(b.dataset.v === lang));
  b.addEventListener("click", () => { localStorage.setItem("lang", b.dataset.v); location.reload(); });
});
document.documentElement.lang = lang;
document.getElementById("title").textContent = t.title;
document.getElementById("pw").placeholder = t.ph;
document.getElementById("btn").textContent = t.btn;
document.getElementById("f").addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = document.getElementById("err");
  err.textContent = "";
  try {
    const r = await fetch("/login", {method: "POST", body: new URLSearchParams(new FormData(e.target))});
    if (r.ok) { location.href = "/"; return; }
    err.textContent = r.status === 429 ? t.many : t.wrong;
  } catch (_) { err.textContent = t.net; }
});
