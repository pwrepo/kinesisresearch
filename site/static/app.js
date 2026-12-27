// Language switch, table of contents and full-text search. No dependencies.
(function () {
  "use strict";

  // ---- language switch ---------------------------------------------------
  // Keep the reader on the same section when they change language.
  document.addEventListener("click", function (event) {
    var link = event.target.closest("[data-lang-link]");
    if (link && window.location.hash) {
      link.setAttribute("href", link.getAttribute("href").split("#")[0] + window.location.hash);
    }
  });

  // ---- table of contents -------------------------------------------------
  var toc = document.querySelector("[data-toc]");
  if (toc) {
    var narrow = window.matchMedia("(max-width: 900px)");
    var syncToc = function () {
      toc.open = !narrow.matches;
    };
    syncToc();
    narrow.addEventListener("change", syncToc);

    var links = Array.prototype.slice.call(toc.querySelectorAll("a[href^='#']"));
    var byId = {};
    var targets = [];
    links.forEach(function (link) {
      var id = decodeURIComponent(link.getAttribute("href").slice(1));
      var el = document.getElementById(id);
      if (el) {
        byId[id] = link;
        targets.push(el);
      }
    });

    var setActive = function () {
      var line = window.scrollY + 120;
      var current = null;
      for (var i = 0; i < targets.length; i++) {
        if (targets[i].getBoundingClientRect().top + window.scrollY <= line) {
          current = targets[i];
        } else {
          break;
        }
      }
      links.forEach(function (link) {
        link.classList.remove("is-active");
        link.removeAttribute("aria-current");
      });
      if (current) {
        var active = byId[current.id];
        active.classList.add("is-active");
        active.setAttribute("aria-current", "location");
      }
    };

    var ticking = false;
    window.addEventListener(
      "scroll",
      function () {
        if (ticking) return;
        ticking = true;
        window.requestAnimationFrame(function () {
          setActive();
          ticking = false;
        });
      },
      { passive: true }
    );
    setActive();

    toc.addEventListener("click", function (event) {
      if (narrow.matches && event.target.closest("a")) {
        toc.open = false;
      }
    });
  }

  // ---- search ------------------------------------------------------------
  var dialog = document.querySelector("[data-search]");
  if (!dialog || typeof dialog.showModal !== "function") return;

  var input = dialog.querySelector("[data-search-input]");
  var status = dialog.querySelector("[data-search-status]");
  var list = dialog.querySelector("[data-search-results]");
  var msg = dialog.dataset;
  var index = null;
  var loading = null;

  function load() {
    if (index) return Promise.resolve(index);
    if (!loading) {
      loading = fetch(msg.index || "/search-index.json")
        .then(function (res) {
          if (!res.ok) throw new Error("HTTP " + res.status);
          return res.json();
        })
        .then(function (data) {
          index = data.map(function (entry) {
            entry.hl = entry.h.toLowerCase();
            entry.tl = entry.t.toLowerCase();
            return entry;
          });
          return index;
        })
        .catch(function (err) {
          loading = null;
          throw err;
        });
    }
    return loading;
  }

  function count(haystack, needle) {
    var n = 0;
    var at = haystack.indexOf(needle);
    while (at !== -1 && n < 6) {
      n++;
      at = haystack.indexOf(needle, at + needle.length);
    }
    return n;
  }

  function find(query) {
    var terms = query
      .toLowerCase()
      .split(/\s+/)
      .filter(function (t) {
        return t.length > 1;
      });
    if (!terms.length) return { terms: terms, hits: [] };
    var hits = [];
    for (var i = 0; i < index.length; i++) {
      var entry = index[i];
      var score = 0;
      for (var j = 0; j < terms.length; j++) {
        var inHead = entry.hl.indexOf(terms[j]) !== -1;
        var inText = count(entry.tl, terms[j]);
        if (!inHead && !inText) {
          score = 0;
          break;
        }
        score += (inHead ? 8 : 0) + inText;
      }
      if (score > 0) hits.push({ score: score, entry: entry });
    }
    hits.sort(function (a, b) {
      return b.score - a.score;
    });
    return { terms: terms, hits: hits };
  }

  function escapeRegExp(text) {
    return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  // Append text to a node, wrapping matched terms in <mark>.
  function highlight(node, text, terms) {
    var pattern = new RegExp("(" + terms.map(escapeRegExp).join("|") + ")", "ig");
    var last = 0;
    var match;
    while ((match = pattern.exec(text))) {
      if (match.index > last) node.appendChild(document.createTextNode(text.slice(last, match.index)));
      var mark = document.createElement("mark");
      mark.textContent = match[0];
      node.appendChild(mark);
      last = match.index + match[0].length;
      if (match[0].length === 0) pattern.lastIndex++;
    }
    if (last < text.length) node.appendChild(document.createTextNode(text.slice(last)));
  }

  function snippet(entry, terms) {
    var at = -1;
    for (var i = 0; i < terms.length; i++) {
      var found = entry.tl.indexOf(terms[i]);
      if (found !== -1 && (at === -1 || found < at)) at = found;
    }
    if (at === -1) at = 0;
    var start = Math.max(0, at - 70);
    var end = Math.min(entry.t.length, at + 170);
    if (start > 0) {
      var space = entry.t.indexOf(" ", start);
      if (space !== -1 && space < at) start = space + 1;
    }
    return (start > 0 ? "\u2026" : "") + entry.t.slice(start, end).trim() + (end < entry.t.length ? "\u2026" : "");
  }

  function render() {
    var query = input.value.trim();
    list.textContent = "";
    if (query.length < 2) {
      status.textContent = msg.msgMin;
      return;
    }
    var result = find(query);
    var shown = result.hits.slice(0, 40);
    if (!result.hits.length) {
      status.textContent = msg.msgNone.replace("{q}", query);
      return;
    }
    if (result.hits.length === 1) {
      status.textContent = msg.msgOne;
    } else if (result.hits.length > shown.length) {
      status.textContent = msg.msgTop.replace("{n}", result.hits.length).replace("{m}", shown.length);
    } else {
      status.textContent = msg.msgMany.replace("{n}", result.hits.length);
    }
    shown.forEach(function (hit) {
      var entry = hit.entry;
      var item = document.createElement("li");
      var link = document.createElement("a");
      link.href = entry.u;
      var page = document.createElement("span");
      page.className = "result-page";
      page.textContent = entry.p;
      var head = document.createElement("span");
      head.className = "result-head";
      highlight(head, entry.h, result.terms);
      var text = document.createElement("span");
      text.className = "result-text";
      highlight(text, snippet(entry, result.terms), result.terms);
      link.appendChild(page);
      link.appendChild(head);
      link.appendChild(text);
      item.appendChild(link);
      list.appendChild(item);
    });
  }

  function open() {
    if (dialog.open) return;
    dialog.showModal();
    input.focus();
    input.select();
    if (!index) {
      status.textContent = msg.msgLoading;
      load().then(render, function () {
        status.textContent = msg.msgError;
      });
    }
  }

  var timer = null;
  input.addEventListener("input", function () {
    window.clearTimeout(timer);
    timer = window.setTimeout(function () {
      if (index) render();
    }, 90);
  });

  document.addEventListener("click", function (event) {
    if (event.target.closest("[data-search-open]")) open();
  });

  // Clicking the backdrop closes the dialog.
  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) dialog.close();
  });

  // A result on the page you are already reading only changes the hash.
  list.addEventListener("click", function (event) {
    if (event.target.closest("a")) dialog.close();
  });

  document.addEventListener("keydown", function (event) {
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) || event.target.isContentEditable;
    if ((event.key === "/" && !typing && !event.metaKey && !event.ctrlKey && !event.altKey) || ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k")) {
      event.preventDefault();
      open();
    }
  });
})();
