const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };

const prefs = load("gg-prefs", { theme: "aurora", autosave: true, solid: false,
  calm: matchMedia("(prefers-reduced-motion: reduce)").matches });
let current = null, quality = "hd", busy = false;

const vibrate = p => { if (!prefs.calm && navigator.userActivation?.hasBeenActive) navigator.vibrate?.(p); };

let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 3800);
}

async function api(path, body) {
  let r;
  try {
    r = await fetch(path, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch { throw new Error("السيرفر غير متصل، شغّل التطبيق أولاً"); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "حدث خطأ غير متوقع");
  return d;
}

/* ---------- الإعدادات ---------- */
function applyPrefs() {
  const root = document.documentElement;
  root.dataset.theme = prefs.theme;
  root.classList.toggle("calm", prefs.calm);
  root.classList.toggle("solid", prefs.solid);
  $$("[data-theme-btn]").forEach(b => b.classList.toggle("on", b.dataset.themeBtn === prefs.theme));
  for (const k of ["autosave", "calm", "solid"]) $("#" + k).checked = prefs[k];
  save("gg-prefs", prefs);
}
$$("[data-theme-btn]").forEach(b => b.onclick = () => { prefs.theme = b.dataset.themeBtn; applyPrefs(); });
for (const k of ["autosave", "calm", "solid"]) $("#" + k).onchange = e => { prefs[k] = e.target.checked; applyPrefs(); };
if (navigator.userAgentData?.brands.some(b => b.brand === "Chromium")) document.documentElement.classList.add("refract");

/* ---------- التنقل ---------- */
function slide(el, target) {
  el.style.left = target.offsetLeft + "px";
  el.style.width = target.offsetWidth + "px";
}
function moveIndicators() {
  slide($(".blob"), $("nav button.active"));
  const q = $(`#quality [data-q="${quality}"]`);
  if (q.offsetWidth) slide($(".pill"), q);
}
$$("nav button").forEach(b => b.onclick = () => {
  $$("nav button").forEach(x => x.classList.toggle("active", x === b));
  $$(".page").forEach(p => p.classList.toggle("active", p.id === b.dataset.page));
  if (b.dataset.page === "library") renderList();
  vibrate(10); moveIndicators(); scrollTo({ top: 0 });
});
addEventListener("resize", moveIndicators);

/* ---------- تفاعلات الزجاج ---------- */
addEventListener("pointermove", e => {
  if (prefs.calm) return;
  for (const g of $$(".glass")) {
    const r = g.getBoundingClientRect();
    g.style.setProperty("--x", e.clientX - r.left + "px");
    g.style.setProperty("--y", e.clientY - r.top + "px");
  }
  const t = e.target.closest?.(".tilt");
  $$(".tilt").forEach(x => { if (x !== t) x.style.transform = ""; });
  if (t) {
    const r = t.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
    t.style.transform = `perspective(400px) rotateX(${-y * 18}deg) rotateY(${x * 18}deg) scale(1.05)`;
  }
}, { passive: true });
addEventListener("pointerup", () => $$(".tilt").forEach(x => x.style.transform = ""));
addEventListener("pointerdown", e => {
  const b = e.target.closest(".btn");
  if (!b || prefs.calm) return;
  const r = b.getBoundingClientRect(), s = document.createElement("span");
  const size = r.width;
  s.className = "ripple";
  s.style.cssText = `width:${size}px;height:${size}px;left:${e.clientX - r.left - size / 2}px;top:${e.clientY - r.top - size / 2}px;visibility:visible`;
  b.append(s); setTimeout(() => s.remove(), 650);
});

/* ---------- جلب الفيديو ---------- */
function detect() {
  const v = $("#url").value.toLowerCase();
  $("#chip-tiktok").classList.toggle("on", v.includes("tiktok.com"));
  $("#chip-instagram").classList.toggle("on", v.includes("instagram.com"));
}
$("#url").oninput = detect;
$("#paste").onclick = async () => {
  try { $("#url").value = await navigator.clipboard.readText(); detect(); vibrate(15); }
  catch { $("#url").focus(); toast("اضغط مطولاً داخل الخانة ثم اختر لصق"); }
};

function fail(msg) {
  toast(msg); vibrate([40, 60, 40]);
  const h = $(".hero");
  h.style.animation = "none"; h.classList.remove("shake"); void h.offsetWidth;
  h.classList.add("shake"); h.style.animation = "";
}

$("#form").onsubmit = async e => {
  e.preventDefault();
  if (busy) return;
  const url = $("#url").value.trim();
  if (!url) return fail("الصق الرابط أولاً");
  busy = true;
  const go = $("#go");
  go.disabled = true; go.classList.add("loading");
  $("#result").hidden = $("#progress").hidden = true;
  $("#skeleton").hidden = false;
  try {
    current = await api("/api/info", { url });
    $("#author").textContent = current.author || "فيديو";
    $("#title").textContent = current.title;
    const dur = current.duration ? ` · ${Math.floor(current.duration / 60)}:${String(current.duration % 60).padStart(2, "0")}` : "";
    const many = current.count > 1 ? ` · ${current.count} مقاطع` : "";
    $("#badge").textContent = (current.platform === "tiktok" ? "تيك توك" : "انستجرام") + dur + many;
    $("#thumb").style.backgroundImage = current.thumbnail ? `url("${current.thumbnail}")` : "";
    $(`#quality [data-q="audio"]`).disabled = !current.ffmpeg;
    if (!current.ffmpeg && quality === "audio") quality = "hd";
    $("#result").hidden = false;
    moveIndicators();
  } catch (err) { fail(err.message); }
  finally { busy = false; go.disabled = false; go.classList.remove("loading"); $("#skeleton").hidden = true; }
};

$$("#quality button").forEach(b => b.onclick = () => {
  quality = b.dataset.q;
  $$("#quality button").forEach(x => x.setAttribute("aria-checked", x === b));
  vibrate(8); moveIndicators();
});

/* ---------- التحميل ---------- */
function setProgress(p) {
  $("#arc").style.strokeDashoffset = 326.7 * (1 - p / 100);
  $("#pct").textContent = p + "%";
}
function saveFile(href) {
  const a = document.createElement("a");
  a.href = href; a.download = "";
  document.body.append(a); a.click(); a.remove();
}

$("#download").onclick = async () => {
  if (busy || !current) return;
  busy = true;
  const btn = $("#download"), item = current, q = quality;
  btn.disabled = true; btn.classList.add("loading");
  $("#files").replaceChildren(); setProgress(0);
  $("#speed").textContent = ""; $("#status").textContent = "جارٍ التحميل…";
  $("#progress").hidden = false;
  $("#progress").scrollIntoView({ behavior: prefs.calm ? "auto" : "smooth", block: "center" });
  try {
    const { id } = await api("/api/download", { url: item.url, quality: q });
    let job;
    do {
      await new Promise(r => setTimeout(r, 600));
      job = await api("/api/jobs/" + id);
      setProgress(job.progress);
      $("#speed").textContent = job.speed ? (job.speed / 1048576).toFixed(1) + " MB/s" : "";
    } while (job.state === "running");
    if (job.state === "error") throw new Error(job.error);
    $("#status").textContent = "تم التحميل بنجاح 🎉";
    $("#speed").textContent = "";
    job.files.forEach((f, i) => {
      const a = document.createElement("a");
      a.className = "btn press"; a.href = `/api/file/${id}/${i}`; a.download = "";
      a.textContent = `حفظ الملف${job.files.length > 1 ? " " + (i + 1) : ""} (${(f.size / 1048576).toFixed(1)} MB)`;
      $("#files").append(a);
    });
    if (prefs.autosave && job.files.length === 1) saveFile(`/api/file/${id}/0`);
    const history = load("gg-history", []);
    history.unshift({ url: item.url, author: item.author, title: item.title, q, date: Date.now() });
    save("gg-history", history.slice(0, 50));
    confetti(); vibrate([30, 40, 80]);
  } catch (err) { $("#progress").hidden = true; fail(err.message); }
  finally { busy = false; btn.disabled = false; btn.classList.remove("loading"); }
};

/* ---------- السجل ---------- */
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text) n.textContent = text;
  return n;
}
function renderList() {
  const list = $("#list"), history = load("gg-history", []);
  list.replaceChildren();
  if (!history.length) return list.append(el("div", "glass card empty", "لسه مفيش تحميلات. أول فيديو هيظهر هنا ✨"));
  history.forEach((h, i) => {
    const card = el("div", "glass card item"), info = el("div"), again = el("button", "mini press", "تحميل مجدداً");
    card.style.animationDelay = Math.min(i, 8) * 60 + "ms";
    info.append(el("p", "", h.author || h.title), el("small", "", new Date(h.date).toLocaleDateString("ar-EG")));
    again.onclick = () => { $("#url").value = h.url; detect(); $('[data-page="home"]').click(); $("#form").requestSubmit(); };
    card.append(info, again); list.append(card);
  });
}
$("#clear").onclick = () => { save("gg-history", []); renderList(); toast("تم مسح السجل"); };
$("#help").onclick = () => $("#sheet").showModal();

/* ---------- الاحتفال ---------- */
function confetti() {
  if (prefs.calm) return;
  const c = $("#confetti"), x = c.getContext("2d");
  c.width = innerWidth; c.height = innerHeight;
  const colors = ["--a", "--b", "--c"].map(v => getComputedStyle(document.documentElement).getPropertyValue(v));
  const parts = Array.from({ length: 120 }, (_, i) => ({ x: c.width / 2, y: c.height * .55,
    vx: (Math.random() - .5) * 13, vy: -Math.random() * 15 - 3, r: Math.random() * 5 + 3, c: colors[i % 3] }));
  let n = 0;
  (function frame() {
    x.clearRect(0, 0, c.width, c.height);
    if (++n > 110) return;
    for (const p of parts) {
      p.vy += .35; p.x += p.vx; p.y += p.vy;
      x.fillStyle = p.c; x.beginPath(); x.arc(p.x, p.y, p.r, 0, 7); x.fill();
    }
    requestAnimationFrame(frame);
  })();
}

applyPrefs();
$('#quality [data-q="hd"]').setAttribute("aria-checked", "true");
document.fonts.ready.then(moveIndicators);
moveIndicators();

// استقبال الرابط من قائمة «مشاركة» بعد تثبيت التطبيق
const shared = new URLSearchParams(location.search);
const incoming = [shared.get("url"), shared.get("text")].find(v => v && v.includes("http"));
if (incoming) { $("#url").value = incoming; detect(); $("#form").requestSubmit(); }
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
