/* A team's report page: the live radar + total in the score panel, the question filters and the judge's own list,
   and opening a section when a link points into it. Without scripts everything still works: the form posts, sections open. */
(function () {
  "use strict";
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };

  /* ── score panel: total out of 100 = 10 × Σ(score × weight) / Σ(weight of scored parts), like the server's judge_totals ── */
  var form = $("#your-scores");
  if (form && form.tagName === "FORM") {
    var crits = $$(".crit", form), me = $("#radar-me"), total = $("#sp-total"), count = $("#sp-n");
    var n = crits.length, R = 86;
    var update = function () {
      var got = 0, wsum = 0, done = 0, pts = [];
      crits.forEach(function (c, i) {
        var on = $("input[type=radio]:checked", c), v = on ? +on.value : 0, w = +c.dataset.weight || 0;
        if (on) { got += v * w; wsum += w; done++; }
        var a = -Math.PI / 2 + i * 2 * Math.PI / n, r = R * v / 10;
        pts.push((130 + r * Math.cos(a)).toFixed(1) + "," + (120 + r * Math.sin(a)).toFixed(1));
      });
      if (me) me.setAttribute("points", pts.join(" "));
      if (total) total.firstChild.nodeValue = wsum ? String(Math.round(10 * got / wsum)) : "—";
      if (count) count.lastChild.nodeValue = done + " of " + n;
    };
    form.addEventListener("change", update);
    update();
  }

  /* ── a link to a section (#questions, #part-by-part) opens it ── */
  function openFromHash() {
    var id = location.hash.slice(1); if (!id) return;
    var el = document.getElementById(id); if (!el) return;
    var d = el.tagName === "DETAILS" ? el : el.closest("details"); if (d) d.open = true;
  }
  window.addEventListener("hashchange", openFromHash); openFromHash();
  $$('a[href^="#"]').forEach(function (a) { a.addEventListener("click", function () { setTimeout(openFromHash, 0); }); });

  /* ── questions: filter by topic; the judge's own list is remembered on this device for this team ── */
  var list = $(".qs[data-team]"); if (!list) return;
  var key = "arb-q-" + list.dataset.team, picked = [], current = "";
  try { picked = JSON.parse(localStorage.getItem(key) || "[]"); } catch (e) { picked = []; }
  /* 1 Dec: the box at the top of the questions shows the sheet as it grows, so a new judge sees where a pick goes */
  var counters = $$("[data-count]"), trayList = $("[data-tray-list]"), trayHelp = $("[data-tray-help]");
  var save = function () {
    try { localStorage.setItem(key, JSON.stringify(picked)); } catch (e) {}
    counters.forEach(function (c) { c.textContent = picked.length; });
    if (trayList) {
      while (trayList.firstChild) trayList.removeChild(trayList.firstChild);
      picked.slice().sort(function (a, b) { return a - b; }).forEach(function (i) {
        var li = $('li[data-i="' + i + '"]', list), ask = li && $(".ask", li);
        if (!ask) return;
        var item = document.createElement("li"); item.textContent = ask.textContent; trayList.appendChild(item);
      });
      trayList.hidden = !picked.length;
    }
    if (trayHelp) trayHelp.hidden = !!picked.length;
  };
  var label = function (box) { var s = box.nextElementSibling; if (s) s.textContent = box.checked ? "★ On my question sheet" : "☆ Add to my question sheet"; };
  var filter = function (cat) {
    current = cat;
    $$(".qf .chip").forEach(function (c) { c.setAttribute("aria-pressed", c.dataset.cat === cat ? "true" : "false"); });
    $$("li", list).forEach(function (li) {
      var i = +li.dataset.i;
      li.hidden = cat === "__mine" ? picked.indexOf(i) < 0 : !!(cat && li.dataset.cat !== cat);
    });
  };
  $$("li", list).forEach(function (li) {
    var i = +li.dataset.i, box = $("[data-pick]", li); if (!box) return;
    box.checked = picked.indexOf(i) >= 0; li.classList.toggle("picked", box.checked); label(box);
    box.addEventListener("change", function () {
      picked = picked.filter(function (x) { return x !== i; }); if (box.checked) picked.push(i);
      li.classList.toggle("picked", box.checked); label(box); save(); if (current === "__mine") filter("__mine");
      if (window.arbToast) window.arbToast(box.checked ? "Added to your question sheet (" + picked.length + " picked). It's at the top of the questions."
                                                       : "Removed from your question sheet (" + picked.length + " picked).");
    });
  });
  $$(".qf .chip").forEach(function (c) { c.addEventListener("click", function () { filter(c.dataset.cat); }); });
  save();
})();
