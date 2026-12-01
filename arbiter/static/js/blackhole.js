/* Falling through the gate (the armillary on the home pages): a link marked data-fall grows the dark from where you clicked over the whole screen, then
   the next page loads. Keyboard, middle-click, new-tab and reduced-motion clicks just follow the link. */
(function () {
  "use strict";
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var veil = document.createElement("div");
  veil.className = "bh-fall-in";
  document.body.appendChild(veil);
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[data-fall]");
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var hole = a.querySelector(".am-core") || a, r = hole.getBoundingClientRect();
    veil.style.setProperty("--fx", (r.left + r.width / 2) + "px");
    veil.style.setProperty("--fy", (r.top + r.height / 2) + "px");
    e.preventDefault();
    veil.classList.add("on");
    setTimeout(function () { location.href = a.href; }, 700);
  });
  // coming back with the browser's Back button: open the dark again
  window.addEventListener("pageshow", function () { veil.classList.remove("on"); });
})();
