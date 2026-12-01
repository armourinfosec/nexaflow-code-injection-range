(function () {
  "use strict";
  var app = document.getElementById("app");
  document.querySelectorAll("[data-toggle-sidebar]").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      app && app.classList.toggle("nav-open");
    });
  });
  document.addEventListener("click", function (e) {
    if (app && app.classList.contains("nav-open") && !e.target.closest("#sidebar")) {
      app.classList.remove("nav-open");
    }
    var menu = document.querySelector(".user-menu[open]");
    if (menu && !e.target.closest(".user-menu")) { menu.removeAttribute("open"); }
  });
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (!window.confirm(form.getAttribute("data-confirm"))) { e.preventDefault(); }
    });
  });
  document.querySelectorAll("button[data-busy]").forEach(function (btn) {
    var form = btn.closest("form");
    if (!form) { return; }
    form.addEventListener("submit", function () {
      window.setTimeout(function () {
        btn.disabled = true;
        btn.textContent = btn.getAttribute("data-busy");
      }, 0);
    });
  });
})();
(function () {
  "use strict";
  document.querySelectorAll("select[data-autosubmit]").forEach(function (sel) {
    sel.addEventListener("change", function () {
      var url = new URL(window.location.href);
      url.search = "";
      url.searchParams.set(sel.name, sel.value);
      window.location.assign(url.toString());
    });
  });
})();
