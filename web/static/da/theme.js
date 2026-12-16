/* DA Alix : mode d'affichage. Script classique, sans dépendance, chargé dans <head> (sans defer)
   pour appliquer le mode avant le premier rendu : aucun éclair.
   - clé localStorage « da-theme » : "system", "dark" (Nuit) ou "light" (Jour) ; sans clé : Système (DESIGN.md :
     suivre prefers-color-scheme, choix manuel mémorisé ; Nuit si le système ne dit rien) ;
   - Nuit et Jour posent data-theme sur <html> ; Système le retire et tokens.css suit prefers-color-scheme ;
   - window.daTheme : get() (mode choisi), resolved() ("dark" ou "light" réellement affiché), set(mode), MODES ;
   - événement « da-theme-change » sur window (detail : mode, resolved) à chaque changement de mode ou du système ;
   - boutons à attribut data-da-theme="system|dark|light" (sélecteur .da-theme-switch) : reliés
     automatiquement, aria-pressed tenu à jour. */
(function () {
  "use strict";
  var KEY = "da-theme";
  var MODES = ["system", "dark", "light"];
  var DEFAULT = "system";
  var root = document.documentElement;
  var mode = DEFAULT;
  var clair = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;

  function valid(m) {
    return MODES.indexOf(m) !== -1;
  }

  function read() {
    try {
      var stored = window.localStorage.getItem(KEY);
      return valid(stored) ? stored : DEFAULT;
    } catch (e) {
      return DEFAULT;
    }
  }

  function resolved() {
    if (mode === "dark" || mode === "light") return mode;
    return clair && clair.matches ? "light" : "dark";
  }

  function sync() {
    var buttons = document.querySelectorAll("[data-da-theme]");
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].setAttribute("aria-pressed", String(buttons[i].getAttribute("data-da-theme") === mode));
    }
  }

  function annonce() {
    try {
      window.dispatchEvent(new CustomEvent("da-theme-change", { detail: { mode: mode, resolved: resolved() } }));
    } catch (e) {
      /* navigateur ancien : pas d'événement */
    }
  }

  function apply(m) {
    mode = m;
    if (m === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", m);
    sync();
  }

  function set(m) {
    if (!valid(m)) return;
    try {
      window.localStorage.setItem(KEY, m);
    } catch (e) {
      /* stockage indisponible : le mode vaut pour cette page seulement */
    }
    apply(m);
    annonce();
  }

  apply(read());

  document.addEventListener("click", function (event) {
    var target = event.target;
    var button = target && target.closest ? target.closest("[data-da-theme]") : null;
    if (button) set(button.getAttribute("data-da-theme"));
  });
  document.addEventListener("DOMContentLoaded", sync);
  window.addEventListener("storage", function (event) {
    if (event.key === KEY) {
      apply(read());
      annonce();
    }
  });
  if (clair) {
    var suivre = function () {
      if (mode === "system") annonce();
    };
    if (clair.addEventListener) clair.addEventListener("change", suivre);
    else if (clair.addListener) clair.addListener(suivre);
  }

  window.daTheme = {
    MODES: MODES.slice(),
    get: function () { return mode; },
    resolved: resolved,
    set: set
  };
})();
