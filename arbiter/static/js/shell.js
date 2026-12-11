/* Arbiter shell: theme toggle, menus, ⌘K palette, cursor spotlight, toast, j/k keys. Plain JS, no library. */
(function () {
  "use strict";
  var root = document.documentElement;
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };
  var typing = function (el) { return el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)); };

  /* ── theme: dark by default, remembered; a View Transition when the browser has one ── */
  function setTheme(t) {
    var go = function () { root.setAttribute("data-theme", t); try { localStorage.setItem("arb-theme", t); } catch (e) {} };
    if (document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) document.startViewTransition(go); else go();
  }
  $$("[data-tt]").forEach(function (b) {
    b.addEventListener("click", function () { setTheme(root.getAttribute("data-theme") === "dark" ? "light" : "dark"); });
  });

  /* ── 11 Dec (audit BUG-018): the CSP allows no inline handlers, so pages say what they want with data- attributes ──
     <form data-confirm="Sure?">  asks first;  <button data-copy data-t="text" data-done="Copied ✓">  copies;
     data-copy-from="id" copies that field's value;  <button data-print>  prints. */
  document.addEventListener("submit", function (e) {
    var q = e.target && e.target.getAttribute && e.target.getAttribute("data-confirm");
    if (q && !window.confirm(q)) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-copy],[data-print]");
    if (!b) return;
    if (b.hasAttribute("data-print")) { window.print(); return; }
    var from = b.getAttribute("data-copy-from"), el = from && document.getElementById(from);
    var text = el ? (el.value || el.textContent) : (b.getAttribute("data-t") || "");
    navigator.clipboard.writeText(text).then(function () { var d = b.getAttribute("data-done"); if (d) b.textContent = d; });
  });

  /* ── menus: one open at a time; close on a click elsewhere or Escape ── */
  var MENUS = "details.drop[open], details.acct[open], details.site-menu[open]";
  document.addEventListener("click", function (e) {
    $$(MENUS).forEach(function (d) {
      if (!d.contains(e.target) && !(d.classList.contains("drop") && d.closest(".site-menu"))) d.removeAttribute("open");
    });
  });

  /* ── toast: window.arbToast("Moved X to #1", {undo: fn, error: false}) ── */
  var toast = $("#toast"), toastTimer;
  window.arbToast = function (text, opt) {
    if (!toast) return;
    opt = opt || {};
    $("#toast-txt").textContent = text;
    var sv = $("#toast-sv");
    sv.textContent = opt.error ? "● not saved" : (opt.status || "● saved");
    sv.classList.toggle("err", !!opt.error);
    toast.classList.toggle("can-undo", !!opt.undo);
    $("#toast-undo").onclick = function () { toast.classList.remove("on"); if (opt.undo) opt.undo(); };
    toast.classList.add("on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toast.classList.remove("on"); }, opt.undo ? 6500 : 3500);
  };

  /* ── ⌘K palette: rail links, account links and the page's own #pal-data items ── */
  var pal = $("#pal"), q = $("#pal-q"), list = $("#pal-list"), items = null, shown = [], sel = 0;
  function collect() {
    var seen = {}, out = [];
    var add = function (label, href, hint, k) {
      if (!label || !href || seen[href]) return;
      seen[href] = 1; out.push({ label: label, href: href, hint: hint || "", k: k || "" });
    };
    var data = $("#pal-data");
    if (data) { try { JSON.parse(data.textContent).forEach(function (i) { add(i.label, i.href, i.hint, i.k); }); } catch (e) {} }
    $$(".rail-nav a.ri, .site-nav .menu a").forEach(function (a) {
      var t = $(".tip", a) || $("b", a); add((t || a).textContent.trim(), a.getAttribute("href"), "Page");
    });
    $$(".acct .menu a").forEach(function (a) { add(a.textContent.trim(), a.getAttribute("href"), "Account"); });
    return out;
  }
  function draw() {
    var term = q.value.trim().toLowerCase();
    shown = items.filter(function (i) { return !term || (i.label + " " + i.hint).toLowerCase().indexOf(term) >= 0; }).slice(0, 40);
    sel = Math.min(sel, Math.max(shown.length - 1, 0));
    list.innerHTML = "";
    if (!shown.length) { var li = document.createElement("li"); li.textContent = "Nothing matches."; li.className = "faint"; list.appendChild(li); return; }
    shown.forEach(function (i, n) {
      var li = document.createElement("li");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", n === sel ? "true" : "false");
      if (i.k) { var k = document.createElement("span"); k.className = "k"; k.textContent = i.k; li.appendChild(k); }
      li.appendChild(document.createTextNode(i.label));
      if (i.hint) { var r = document.createElement("span"); r.className = "r"; r.textContent = i.hint; li.appendChild(r); }
      li.addEventListener("click", function () { location.href = i.href; });
      li.addEventListener("mousemove", function () { if (sel !== n) { sel = n; mark(); } });
      list.appendChild(li);
    });
  }
  function mark() {
    $$("li", list).forEach(function (li, n) { li.setAttribute("aria-selected", n === sel ? "true" : "false"); });
    var cur = list.children[sel]; if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: "nearest" });
  }
  function openPal() {
    if (!pal) return;
    items = items || collect(); q.value = ""; sel = 0; draw();
    pal.classList.add("on"); q.focus();
  }
  function closePal() { if (pal) pal.classList.remove("on"); }
  window.arbPalette = openPal;
  $$("[data-pal]").forEach(function (b) { b.addEventListener("click", openPal); });
  if (pal) {
    pal.addEventListener("click", function (e) { if (e.target === pal) closePal(); });
    q.addEventListener("input", function () { sel = 0; draw(); });
    q.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { sel = Math.min(sel + 1, shown.length - 1); mark(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); mark(); e.preventDefault(); }
      else if (e.key === "Enter" && shown[sel]) { location.href = shown[sel].href; }
    });
  }

  /* ── keys: ⌘K / Ctrl+K / "/" find, Escape closes, j/k click the page's [data-key] links ── */
  document.addEventListener("keydown", function (e) {
    if ((e.metaKey || e.ctrlKey) && (e.key === "k" || e.key === "K")) { e.preventDefault(); pal && pal.classList.contains("on") ? closePal() : openPal(); return; }
    if (e.key === "Escape") { closePal(); $$(MENUS).forEach(function (d) { d.removeAttribute("open"); }); return; }
    if (typing(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "/") { e.preventDefault(); openPal(); return; }
    var go = $('[data-key="' + e.key + '"]');
    if (go && (e.key === "j" || e.key === "k")) { e.preventDefault(); go.click(); }
  });

  /* ── how-to blocks: open on a first visit; once someone folds one away it stays folded (on this device) ── */
  $$("details[data-remember]").forEach(function (d) {
    var key = d.getAttribute("data-remember");
    try { if (localStorage.getItem(key) === "closed") d.open = false; } catch (e) {}
    d.addEventListener("toggle", function () { try { localStorage.setItem(key, d.open ? "open" : "closed"); } catch (e) {} });
  });

  /* ── spotlight: cards with .spot light up under the cursor ── */
  var spotEv = null, spotQueued = false;                      // at most one update per frame, not one per mouse event
  document.addEventListener("pointermove", function (e) {
    if (e.pointerType !== "mouse") return;
    spotEv = e;
    if (spotQueued) return;
    spotQueued = true;
    requestAnimationFrame(function () {
      spotQueued = false;
      var c = spotEv.target.closest && spotEv.target.closest(".spot"); if (!c) return;
      var r = c.getBoundingClientRect();
      c.style.setProperty("--mx", (spotEv.clientX - r.left) + "px");
      c.style.setProperty("--my", (spotEv.clientY - r.top) + "px");
    });
  }, { passive: true });
})();
