/* Reader behaviour: cited-unit highlight, theme, and search. No archive code
   runs on this page; this file is the only script the CSP allows. */
(function () {
  "use strict";

  var root = document.documentElement;
  var THEME_KEY = "grounded-wiki-theme";
  var btn = document.getElementById("gw-theme");

  function applyTheme(theme, persist) {
    var dark = theme === "dark";
    root.classList.toggle("gw-dark", dark);
    if (btn) {
      btn.textContent = dark ? "Light" : "Dark";
      btn.setAttribute("aria-pressed", dark ? "true" : "false");
    }
    if (persist) {
      try {
        localStorage.setItem(THEME_KEY, dark ? "dark" : "light");
      } catch (error) {
        /* storage can be disabled; the choice still applies for this page */
      }
    }
  }

  var stored = null;
  try {
    stored = localStorage.getItem(THEME_KEY);
  } catch (error) {
    stored = null;
  }
  var prefersDark =
    window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  applyTheme(stored || (prefersDark ? "dark" : "light"), false);

  if (btn) {
    btn.addEventListener("click", function () {
      applyTheme(root.classList.contains("gw-dark") ? "light" : "dark", true);
    });
  }

  function normalize(value) {
    return (value || "")
      .replace(/\u00ad/g, "")
      .replace(/\u00a0/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  /* Extracted text drops reference markers and edit chrome, so compare against
     a clone with those removed before falling back to the raw text. */
  function visibleText(node) {
    var clone = node.cloneNode(true);
    var junk = clone.querySelectorAll(
      "sup.reference, .mw-editsection, .noprint, style, script",
    );
    for (var i = 0; i < junk.length; i += 1) {
      junk[i].remove();
    }
    return normalize(clone.textContent);
  }

  function matches(node, quote) {
    if (normalize(node.textContent).indexOf(quote) !== -1) {
      return true;
    }
    return visibleText(node).indexOf(quote) !== -1;
  }

  function findBlock(main, quote) {
    var selector = [
      "p",
      "li",
      "dd",
      "dt",
      "blockquote",
      "figcaption",
      "caption",
      "td",
      "th",
      "h2",
      "h3",
      "h4",
      "h5",
      "h6",
      "div.mwe-math-element",
    ].join(",");
    var best = null;
    var bestLength = Infinity;
    var nodes = main.querySelectorAll(selector);
    for (var i = 0; i < nodes.length; i += 1) {
      if (!matches(nodes[i], quote)) {
        continue;
      }
      var text = normalize(nodes[i].textContent);
      if (text.length < bestLength) {
        best = nodes[i];
        bestLength = text.length;
      }
    }
    return best;
  }

  function findRow(main, cells) {
    var wanted = cells.map(function (cell) {
      return normalize(cell);
    });
    var rows = main.querySelectorAll("tr");
    for (var i = 0; i < rows.length; i += 1) {
      var rowCells = rows[i].querySelectorAll("td, th");
      if (rowCells.length !== wanted.length) {
        continue;
      }
      var equal = true;
      for (var j = 0; j < rowCells.length; j += 1) {
        var text = normalize(rowCells[j].textContent);
        if (text !== wanted[j] && visibleText(rowCells[j]) !== wanted[j]) {
          equal = false;
          break;
        }
      }
      if (equal) {
        return rows[i];
      }
    }
    return null;
  }

  function markCited(element) {
    if (!element) {
      return false;
    }
    element.classList.add("gw-cited");
    var figure = element.closest("figure");
    if (figure && element.tagName.toLowerCase() === "figcaption") {
      figure.classList.add("gw-cited-figure");
    }
    var row = element.closest("tr");
    if (row) {
      row.classList.add("gw-cited-row");
    }
    element.scrollIntoView({ block: "center", behavior: "auto" });
    return true;
  }

  function highlightCited() {
    var main = document.getElementById("gw-main");
    var dataNode = document.getElementById("gw-cited-data");
    if (!main || !dataNode) {
      return;
    }
    var data = null;
    try {
      data = JSON.parse(dataNode.textContent || "null");
    } catch (error) {
      data = null;
    }
    var quote = data && data.text ? normalize(data.text) : "";
    if (quote) {
      var element = null;
      if (data.kind === "table_row" && data.cells && data.cells.length) {
        element = findRow(main, data.cells);
      }
      if (!element) {
        element = findBlock(main, quote);
      }
      if (markCited(element)) {
        return;
      }
    }
    var hash = window.location.hash ? window.location.hash.slice(1) : "";
    if (hash) {
      var target = document.getElementById(decodeURIComponent(hash));
      if (target) {
        target.classList.add("gw-anchor");
        target.scrollIntoView({ block: "start", behavior: "auto" });
        return;
      }
    }
    /* No cited unit and no anchor: stay at the top of the article. */
    window.scrollTo(0, 0);
  }

  var form = document.querySelector(".gw-search");
  if (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var input = form.querySelector('input[name="q"]');
      var query = input ? input.value.trim() : "";
      if (!query) {
        return;
      }
      fetch("/api/search?q=" + encodeURIComponent(query) + "&limit=1")
        .then(function (response) {
          if (!response.ok) {
            throw new Error("search failed");
          }
          return response.json();
        })
        .then(function (body) {
          if (body.hits && body.hits.length) {
            window.location.assign("/article/" + encodeURI(body.hits[0].path));
          } else {
            window.location.assign("/?ask=" + encodeURIComponent(query));
          }
        })
        .catch(function () {
          form.submit();
        });
    });
  }

  document.addEventListener("keydown", function (event) {
    var tag = (event.target && event.target.tagName) || "";
    var typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
    if (event.key === "/" && !typing) {
      event.preventDefault();
      var input = document.getElementById("gw-q");
      if (input) {
        input.focus();
      }
    }
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", highlightCited);
  } else {
    highlightCited();
  }
})();
