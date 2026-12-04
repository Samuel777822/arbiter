/* The certificate design editor (4 Dec, boss). templates/certs/_design.html.
   - Upload with a live progress bar, then "Reading your design…" while Arbiter checks it, so a slow upload never looks stuck.
   - A click on the design places the name, Arbiter's QR code or the award badge; "Erase an area" drags a box.
   Everything is saved in percent of the design, so it is the same on any screen size. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };

  /* ── upload with progress ── */
  var up = $("cd-upload");
  if (up && window.XMLHttpRequest && window.FormData) {
    var file = $("cd-file"), label = $("cd-file-t");
    file.addEventListener("change", function () { if (file.files[0]) label.textContent = file.files[0].name; });
    up.addEventListener("submit", function (e) {
      if (!file.files[0]) return;
      e.preventDefault();
      var box = $("cd-progress"), bar = $("cd-bar"), msg = $("cd-msg"), go = $("cd-go");
      var mb = (file.files[0].size / 1048576).toFixed(1);
      box.hidden = false; go.disabled = true; file.disabled = false;
      var xhr = new XMLHttpRequest();
      xhr.open("POST", up.action);
      xhr.upload.onprogress = function (ev) {
        if (!ev.lengthComputable) { msg.textContent = "Uploading " + mb + " MB…"; return; }
        var p = Math.round(ev.loaded / ev.total * 100);
        bar.style.transform = "scaleX(" + (p / 100) + ")";
        msg.textContent = "Uploading… " + p + "% of " + mb + " MB";
      };
      xhr.upload.onload = function () {
        bar.style.transform = "scaleX(1)"; box.classList.add("reading");
        msg.textContent = "Uploaded. Reading your design: finding where the name goes and anything to erase (about 10 seconds)…";
      };
      xhr.setRequestHeader("X-CD-Upload", "1");        /* the server answers {next: url} instead of a redirect, so the message survives */
      xhr.onload = function () {
        var next = window.location.pathname;
        try { next = JSON.parse(xhr.responseText).next || next; } catch (err) { /* an error page: show it */ document.open(); document.write(xhr.responseText); document.close(); return; }
        /* same path + only a new #hash would not reload the page, so the new design would not show: always reload */
        if (next === window.location.pathname) { window.location.hash = "cd"; window.location.reload(); }
        else { window.location.assign(next + "#cd"); }
      };
      xhr.onerror = function () { box.classList.remove("reading"); go.disabled = false; msg.textContent = "The upload failed. Check your connection and try again."; };
      xhr.send(new FormData(up));
    });
  }

  /* ── placing things on the design ── */
  var stage = $("cd-stage"), form = $("cd-form");
  if (!stage || !form || !stage.classList.contains("edit")) return;
  var boxesEl = $("cd-boxes"), erasedEl = $("cd-erased"), eraseIn = $("erase");
  var boxes = [];
  try { boxes = JSON.parse(eraseIn.value || "[]"); } catch (err) { boxes = []; }
  var tool = function () { var r = document.querySelector('input[name="cd-tool"]:checked'); return r ? r.value : "name"; };
  var pct = function (ev) {
    var r = stage.getBoundingClientRect();
    return { x: Math.max(0, Math.min(100, (ev.clientX - r.left) / r.width * 100)), y: Math.max(0, Math.min(100, (ev.clientY - r.top) / r.height * 100)) };
  };
  var r1 = function (n) { return Math.round(n * 10) / 10; };

  function drawBoxes() {
    boxesEl.innerHTML = ""; erasedEl.innerHTML = "";
    boxes.forEach(function (b, i) {
      var d = document.createElement("span");
      d.className = "cd-box";
      d.style.left = b.x0 + "%"; d.style.top = b.y0 + "%"; d.style.width = (b.x1 - b.x0) + "%"; d.style.height = (b.y1 - b.y0) + "%";
      d.title = (b.what || "Erased area") + " (erased)";
      boxesEl.appendChild(d);
      var chip = document.createElement("button");
      chip.type = "button"; chip.className = "cd-chip";
      chip.textContent = "✕ " + (b.what || "Erased area " + (i + 1));
      chip.title = "Stop erasing this area";
      chip.addEventListener("click", function () { boxes.splice(i, 1); sync(); });
      erasedEl.appendChild(chip);
    });
    if (boxes.length) {
      var l = document.createElement("span"); l.className = "cd-erased-l"; l.textContent = "Erased (click to keep it after all):";
      erasedEl.insertBefore(l, erasedEl.firstChild);
    }
  }
  function sync() {
    eraseIn.value = JSON.stringify(boxes.map(function (b) { return { x0: r1(b.x0), y0: r1(b.y0), x1: r1(b.x1), y1: r1(b.y1), what: b.what || "" }; }));
    drawBoxes();
  }
  function place(name, p) {
    var pin = $("cd-pin-" + name); if (!pin) return;
    pin.hidden = false; pin.style.left = p.x + "%"; pin.style.top = p.y + "%";
    $(name + "_x").value = r1(p.x); $(name + "_y").value = r1(p.y);
    if (name === "award") $("award_mode").value = "badge";
  }

  var start = null, live = null;
  stage.addEventListener("pointerdown", function (ev) {
    if (tool() !== "erase") return;
    ev.preventDefault();
    start = pct(ev);
    live = document.createElement("span"); live.className = "cd-box live"; boxesEl.appendChild(live);
    stage.setPointerCapture(ev.pointerId);
  });
  stage.addEventListener("pointermove", function (ev) {
    if (!start || !live) return;
    var p = pct(ev);
    live.style.left = Math.min(start.x, p.x) + "%"; live.style.top = Math.min(start.y, p.y) + "%";
    live.style.width = Math.abs(p.x - start.x) + "%"; live.style.height = Math.abs(p.y - start.y) + "%";
  });
  stage.addEventListener("pointerup", function (ev) {
    if (tool() === "erase") {
      if (!start) return;
      var p = pct(ev), b = { x0: Math.min(start.x, p.x), y0: Math.min(start.y, p.y), x1: Math.max(start.x, p.x), y1: Math.max(start.y, p.y), what: "" };
      start = null; live = null;
      if (b.x1 - b.x0 > 0.5 && b.y1 - b.y0 > 0.5) boxes.push(b);
      sync();
      return;
    }
    place(tool(), pct(ev));
  });
  $("award_mode").addEventListener("change", function () { $("cd-pin-award").hidden = this.value !== "badge"; });
  drawBoxes();
})();
