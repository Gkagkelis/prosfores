/* Prosfores — static front end. Reads data/deals.json (free deals and, per
   list, only the NUMBER of Premium deals) and data/tree.json. Premium deals
   are never sent to the browser by this file set. */
(function () {
  "use strict";

  var TZ = "Europe/Athens";
  var money = new Intl.NumberFormat("el-GR", { style: "currency", currency: "EUR" });
  var state = { cats: [], byId: {}, bySlug: {}, sort: "score", updated: null, freeN: 5, topN: 15 };
  var scrollMemory = {};
  var jumpToTop = false;
  var $ = function (id) { return document.getElementById(id); };

  // ---------- look of each category ----------
  var ICONS = {
    "Τεχνολογία & Ηλεκτρονικά": '<rect x="6.5" y="2.5" width="11" height="19" rx="2.5"/><path d="M10.5 18h3"/>',
    "Σπίτι & Κήπος": '<path d="M3 11.5L12 4l9 7.5"/><path d="M5.5 10v10h13V10"/><path d="M10 20v-5.5h4V20"/>',
    "Μόδα & Υπόδηση": '<path d="M9 3.5 4 6l1.8 4.6 2.7-1V20.5h7V9.6l2.7 1L20 6l-5-2.5a3 3 0 0 1-6 0z"/>',
    "Καλλυντικά & Περιποίηση": '<path d="M11 3l1.7 4.6L17.3 9.3l-4.6 1.7L11 15.6 9.3 11 4.7 9.3l4.6-1.7z"/><path d="M18 14.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/>',
    "Υγεία & Φαρμακείο": '<rect x="3.5" y="3.5" width="17" height="17" rx="4.5"/><path d="M12 8v8M8 12h8"/>',
    "Σούπερ Μάρκετ": '<path d="M2.5 3.5h2.6l2.3 11.2h10.7l2-7.7H6.1"/><circle cx="9.3" cy="19.2" r="1.4"/><circle cx="17" cy="19.2" r="1.4"/>',
    "Βρέφη & Παιδιά": '<circle cx="12" cy="9.5" r="5.5"/><path d="M12 15v2.5M9.5 21c0-1.8 1.1-3 2.5-3s2.5 1.2 2.5 3"/><path d="M10 8.7h.01M14 8.7h.01"/>',
    "Αθλητισμός & Γυμναστική": '<path d="M6.5 7v10M17.5 7v10M3.5 9.5v5M20.5 9.5v5M6.5 12h11"/>',
    "Ταξίδια": '<rect x="3" y="7.5" width="18" height="12.5" rx="2.5"/><path d="M9 7.5V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5v2M3 13h18"/>',
    "Αυτοκίνητα & Μηχανές": '<path d="M3.5 16.5v-3.8L5.6 7.5h12.8l2.1 5.2v3.8"/><path d="M3.5 12.7h17M3.5 16.5h2M18.5 16.5h2M9.5 16.5h5"/><circle cx="7.5" cy="16.8" r="1.8"/><circle cx="16.5" cy="16.8" r="1.8"/>',
    "Υπηρεσίες & Μασάζ": '<path d="M12 20.5c-4.8 0-8-3-8-7.5 3.6 0 6.6 1.8 8 4.6 1.4-2.8 4.4-4.6 8-4.6 0 4.5-3.2 7.5-8 7.5z"/><path d="M12 17.6c-1.9-2.9-1.9-8 0-12.1 1.9 4.1 1.9 9.2 0 12.1z"/>',
    "Φαγητό": '<path d="M6 3v5.5a3 3 0 0 0 6 0V3M9 11.5V21M9 3v5"/><path d="M17.5 3c-1.8 1.6-2.3 4.2-2.3 6.5 0 1.8.9 2.8 2.3 2.8V21"/>'
  };
  var TAG = '<path d="M3.5 12.2V4.5a1 1 0 0 1 1-1h7.7l8.3 8.3a1 1 0 0 1 0 1.4l-7.3 7.3a1 1 0 0 1-1.4 0z"/><circle cx="8" cy="8" r="1.3"/>';
  var HUES = {
    "Τεχνολογία & Ηλεκτρονικά": "#35507f", "Σπίτι & Κήπος": "#3d6b4f", "Μόδα & Υπόδηση": "#8a4560",
    "Καλλυντικά & Περιποίηση": "#7a4f86", "Υγεία & Φαρμακείο": "#2f6f73", "Σούπερ Μάρκετ": "#8a5a1c",
    "Βρέφη & Παιδιά": "#9a5537", "Αθλητισμός & Γυμναστική": "#355f86", "Ταξίδια": "#2d6377",
    "Αυτοκίνητα & Μηχανές": "#4b5257", "Υπηρεσίες & Μασάζ": "#6e5180", "Φαγητό": "#8c4a35"
  };
  // Everyday needs, for the home page section of the same name.
  var EVERYDAY = ["Σούπερ Μάρκετ", "Υγεία & Φαρμακείο", "Βρέφη & Παιδιά", "Σπίτι & Κήπος", "Καλλυντικά & Περιποίηση"];

  function icon(name, cls) {
    var span = document.createElement("span");
    span.className = cls || "ico";
    span.setAttribute("aria-hidden", "true");
    span.innerHTML = '<svg viewBox="0 0 24 24">' + (ICONS[name] || TAG) + "</svg>";
    return span;
  }

  // ---------- helpers ----------
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }

  function link(href, cls, text) {
    var a = el("a", cls, text);
    a.href = href;
    a.addEventListener("click", function () { jumpToTop = true; });
    return a;
  }

  // accent-free, lowercase, final sigma folded: "Καφετιέρα" ~ "καφετιερα"
  function fold(s) {
    return (s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/ς/g, "σ");
  }

  function slugify(s) {
    var map = { "α":"a","β":"v","γ":"g","δ":"d","ε":"e","ζ":"z","η":"i","θ":"th","ι":"i","κ":"k","λ":"l","μ":"m",
      "ν":"n","ξ":"x","ο":"o","π":"p","ρ":"r","σ":"s","τ":"t","υ":"y","φ":"f","χ":"ch","ψ":"ps","ω":"o" };
    return fold(s).replace(/[α-ω]/g, function (c) { return map[c] || ""; })
      .replace(/&/g, " ").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "x";
  }

  function hrefOf(cat, sub) {
    if (!cat) return "#/";
    return "#/" + cat.slug + (sub ? "/" + sub.slug : "");
  }

  function fmtDateTime(iso) {
    var d = new Date(iso);
    var day = new Intl.DateTimeFormat("el-GR", { timeZone: TZ, day: "numeric", month: "long" }).format(d);
    var time = new Intl.DateTimeFormat("el-GR", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(d);
    return day + ", " + time;
  }

  function fmtShort(iso) {
    var d = new Date(iso);
    return new Intl.DateTimeFormat("el-GR", { timeZone: TZ, day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(d);
  }

  function expiresTime(d) {          // "31/12/2026" -> sortable number
    if (!d.expires) return Infinity;
    var p = d.expires.split("/");
    return new Date(+p[2], +p[1] - 1, +p[0]).getTime();
  }

  function daysLeft(d) {
    if (!d.expires || !state.updated) return null;
    var p = d.expires.split("/");
    var end = Date.UTC(+p[2], +p[1] - 1, +p[0]);
    var u = new Date(state.updated);
    var today = Date.UTC(u.getUTCFullYear(), u.getUTCMonth(), u.getUTCDate());
    return Math.round((end - today) / 864e5);
  }

  var SORTERS = {
    score: function (a, b) { return b.score - a.score; },
    saving: function (a, b) { return (b.saving || 0) - (a.saving || 0) || b.score - a.score; },
    drop: function (a, b) { return (b.drop || 0) - (a.drop || 0) || b.score - a.score; },
    "new": function (a, b) { return (Date.parse(b.published) || 0) - (Date.parse(a.published) || 0); },
    expiring: function (a, b) { return expiresTime(a) - expiresTime(b) || b.score - a.score; }
  };

  function safeUrl(u) { return /^https:\/\//i.test(u || "") ? u : null; }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function sorted(list) { return list.slice().sort(SORTERS[state.sort]); }
  function deals(ids) { return sorted(ids.map(function (id) { return state.byId[id]; }).filter(Boolean)); }
  function label(d) { return d.subcategory && d.subcategory !== "Γενικά" ? d.subcategory : d.category; }

  // ---------- one deal ----------
  function card(d) {
    var li = el("li", "card");

    var media = el("div", "media");
    var img = safeUrl(d.img);
    if (img) {
      var im = document.createElement("img");
      im.src = img;
      im.alt = "";
      im.loading = "lazy";
      im.decoding = "async";
      im.referrerPolicy = "no-referrer";
      im.width = 400;
      im.height = 300;
      im.addEventListener("error", function () { media.classList.add("noimg"); im.remove(); });
      media.appendChild(im);
    } else {
      media.classList.add("noimg");
    }
    var ph = el("span", "ph");
    ph.appendChild(icon(d.category, "ph-ico"));
    media.appendChild(ph);
    if (d.drop) media.appendChild(el("span", "badge", "-" + Math.round(d.drop) + "%"));
    li.appendChild(media);

    var body = el("div", "body");
    var meta = el("p", "meta");
    meta.appendChild(el("span", "cat", label(d)));
    if (d.shop) meta.appendChild(el("span", "shop", d.shop));
    body.appendChild(meta);
    body.appendChild(el("h3", "title", d.title));

    var price = el("div", "price");
    price.appendChild(el("strong", "now", money.format(d.price)));
    if (d.old_price) {
      var ref = el("p", "ref");
      var refLabel = d.ref === "history" ? "Υψηλότερη που καταγράψαμε" : "Τιμή αναφοράς πηγής";
      ref.appendChild(el("span", null, refLabel + " "));
      ref.appendChild(el("s", null, money.format(d.old_price)));
      price.appendChild(ref);
    }
    body.appendChild(price);
    if (d.saving) {
      var sv = el("p", "saving");
      sv.appendChild(el("span", null, "Εξοικονόμηση "));
      sv.appendChild(el("strong", null, money.format(d.saving)));
      body.appendChild(sv);
    }

    var facts = el("ul", "facts");
    var names = (d.sources || []).join(", ");
    facts.appendChild(el("li", null, (d.source_count > 1 ? "Σε " + d.source_count + " site: " : "Πηγή: ") + names));
    var left = daysLeft(d);
    if (d.expires) {
      facts.appendChild(el("li", left !== null && left <= 2 ? "soon" : null,
        left === 0 ? "Λήγει σήμερα" : left === 1 ? "Λήγει αύριο" : "Λήγει " + d.expires));
    }
    if (state.updated) facts.appendChild(el("li", null, "Ελέγχθηκε " + fmtShort(state.updated)));
    body.appendChild(facts);

    var href = safeUrl(d.url);
    if (href) {
      var a = el("a", "cta", "Δες την προσφορά");
      a.href = href;
      a.target = "_blank";
      a.rel = "noopener";
      a.appendChild(el("span", "sr", " (ανοίγει τη σελίδα της πηγής σε νέα καρτέλα)"));
      a.appendChild(el("span", "cta-arrow", "↗"));
      body.appendChild(a);
    }
    li.appendChild(body);
    return li;
  }

  // The honest Premium panel: says how many more top deals this list has,
  // offers nothing that cannot be done yet.
  function premiumPanel(locked, tag) {
    var box = el(tag || "li", "premium");
    var top = el("div", "premium-top");
    top.appendChild(el("span", "premium-badge", "Premium"));
    top.appendChild(el("span", "premium-n", "+" + locked));
    box.appendChild(top);
    box.appendChild(el("p", "premium-title", plural(locked, "ακόμη κορυφαία προσφορά", "ακόμη κορυφαίες προσφορές") + " σε αυτή τη λίστα"));
    box.appendChild(el("p", "premium-text", "Ανακάλυψε ακόμα περισσότερες κορυφαίες προσφορές. Το Premium ξεκλειδώνει όλες τις καλύτερες επιλογές, το ιστορικό τιμών και τις έξυπνες λειτουργίες εξοικονόμησης."));
    box.appendChild(el("p", "premium-soon", "Δωρεάν Premium πρόσβαση · ανοίγει σύντομα"));
    return box;
  }

  // ---------- blocks ----------
  function grid(list, locked) {
    var ol = el("ol", "grid");
    list.forEach(function (d) { ol.appendChild(card(d)); });
    if (locked > 0) ol.appendChild(premiumPanel(locked));
    return list.length || locked ? ol : null;
  }

  function rail(title, list, opts) {
    opts = opts || {};
    if (!list.length && !opts.locked) return null;
    var sec = el("section", "rail-block");
    if (opts.hue) sec.style.setProperty("--c", opts.hue);
    var head = el("div", "rail-head");
    var h = el("h2", "rail-title");
    if (opts.icon) h.appendChild(icon(opts.icon, "ico sm"));
    var t = el("span", "rail-name");
    t.appendChild(el("span", null, title));
    if (opts.sub) t.appendChild(el("small", null, opts.sub));
    h.appendChild(t);
    head.appendChild(h);
    var nav = el("div", "rail-nav");
    if (opts.more) nav.appendChild(link(opts.more.href, "more", opts.more.label));
    var prev = el("button", "arrow", "‹"), next = el("button", "arrow", "›");
    prev.type = next.type = "button";
    prev.setAttribute("aria-label", "Προηγούμενες");
    next.setAttribute("aria-label", "Επόμενες");
    nav.appendChild(prev);
    nav.appendChild(next);
    head.appendChild(nav);
    sec.appendChild(head);

    var track = el("ol", "rail");
    list.forEach(function (d) { track.appendChild(card(d)); });
    if (opts.locked) track.appendChild(premiumPanel(opts.locked));
    sec.appendChild(track);
    var step = function (dir) {
      track.scrollBy({ left: dir * Math.max(track.clientWidth * 0.85, 240), behavior: "smooth" });
    };
    prev.addEventListener("click", function () { step(-1); });
    next.addEventListener("click", function () { step(1); });
    var sync = function () {
      prev.disabled = track.scrollLeft < 4;
      next.disabled = track.scrollLeft + track.clientWidth > track.scrollWidth - 4;
    };
    track.addEventListener("scroll", sync, { passive: true });
    requestAnimationFrame(sync);
    return sec;
  }

  function hero(opts) {
    var h = el("header", "hero" + (opts.cls ? " " + opts.cls : ""));
    if (opts.hue) h.style.setProperty("--c", opts.hue);
    if (opts.icon) h.appendChild(icon(opts.icon, "ico lg"));
    var txt = el("div", "hero-text");
    if (opts.kicker) txt.appendChild(opts.kickerHref ? link(opts.kickerHref, "kicker", opts.kicker) : el("p", "kicker", opts.kicker));
    var h1 = el("h1", null, opts.title);
    h1.tabIndex = -1;
    h1.id = "view-title";
    txt.appendChild(h1);
    if (opts.sub) txt.appendChild(el("p", "hero-sub", opts.sub));
    h.appendChild(txt);
    return h;
  }

  function pager(prevItem, nextItem) {
    var p = el("nav", "pager");
    p.setAttribute("aria-label", "Συνέχεια");
    var mk = function (item, dir) {
      if (!item) { p.appendChild(el("span", "pager-gap")); return; }
      var a = link(item.href, "pager-link " + dir);
      a.appendChild(el("small", null, dir === "prev" ? "‹ Προηγούμενη" : "Επόμενη ›"));
      a.appendChild(el("strong", null, item.name));
      p.appendChild(a);
    };
    mk(prevItem, "prev");
    mk(nextItem, "next");
    return p;
  }

  function catStats(cat) {
    var ids = {};
    cat.top.forEach(function (id) { ids[id] = 1; });
    cat.subcategories.forEach(function (s) { s.top.forEach(function (id) { ids[id] = 1; }); });
    var best = 0, bestSaving = 0;
    Object.keys(ids).forEach(function (id) {
      var d = state.byId[id];
      if (d && d.drop > best) best = d.drop;
      if (d && d.saving > bestSaving) bestSaving = d.saving;
    });
    return { topCount: cat.top.length + cat.locked, best: best, bestSaving: bestSaving };
  }

  function allDeals() { return Object.keys(state.byId).map(function (id) { return state.byId[id]; }); }

  // at most `per` deals from one category, so a section is not one category
  function varied(list, n, per) {
    var seen = {}, out = [];
    list.forEach(function (d) {
      if (out.length >= n) return;
      seen[d.category] = (seen[d.category] || 0) + 1;
      if (seen[d.category] <= per) out.push(d);
    });
    return out;
  }

  // ---------- views ----------
  function viewHome() {
    var all = allDeals();
    var lockedTotal = state.cats.reduce(function (n, c) { return n + c.locked; }, 0);
    var out = [hero({
      cls: "home",
      title: "Οι καλύτερες προσφορές της ημέρας, ελεγμένες.",
      sub: "Ψάχνουμε κάθε μέρα σε ελληνικά site, πετάμε τις διπλές και όσες έχουν ύποπτες τιμές, και κρατάμε τις καλύτερες σε " +
           plural(state.cats.length, "κατηγορία", "κατηγορίες") + "."
    })];

    var head = el("div", "section-head");
    head.appendChild(el("h2", "section-title", "Κατηγορίες"));
    out.push(head);
    var tiles = el("ul", "tiles");
    state.cats.forEach(function (c) {
      var li = el("li");
      var a = link(hrefOf(c), "tile");
      a.style.setProperty("--c", c.hue);
      a.appendChild(icon(c.name, "ico"));
      var t = el("span", "tile-text");
      t.appendChild(el("strong", "tile-name", c.name));
      var bits = [c.stats.topCount + " κορυφαίες"];
      if (c.stats.best) bits.push("έως -" + c.stats.best + "%");
      t.appendChild(el("span", "tile-meta", bits.join(" · ")));
      a.appendChild(t);
      li.appendChild(a);
      tiles.appendChild(li);
    });
    out.push(tiles);

    var byScore = all.slice().sort(SORTERS.score);
    out.push(rail("Κορυφαίες σήμερα", varied(byScore, 12, 2), { sub: "Η καλύτερη συνολική βαθμολογία ανεξαρτήτως κατηγορίας" }));
    var bySaving = all.filter(function (d) { return d.saving; }).sort(SORTERS.saving);
    out.push(rail("Μεγαλύτερη εξοικονόμηση", varied(bySaving, 12, 3), { sub: "Σε ευρώ, όχι σε ποσοστό" }));
    var everyday = all.filter(function (d) { return EVERYDAY.indexOf(d.category) >= 0; }).sort(SORTERS.score);
    out.push(rail("Καθημερινές ανάγκες", varied(everyday, 12, 4), { sub: "Σούπερ μάρκετ, φαρμακείο, παιδί, σπίτι, περιποίηση" }));
    var cutoff = state.updated ? Date.parse(state.updated) - 48 * 3600e3 : 0;
    var fresh = all.filter(function (d) { return Date.parse(d.published) >= cutoff; }).sort(SORTERS["new"]);
    out.push(rail("Νέες προσφορές", varied(fresh, 12, 3), { sub: "Εμφανίστηκαν τις τελευταίες 48 ώρες" }));
    var soon = all.filter(function (d) { var l = daysLeft(d); return l !== null && l >= 0 && l <= 3; }).sort(SORTERS.expiring);
    out.push(rail("Λήγουν σύντομα", varied(soon, 12, 3), { sub: "Μόνο όσες έχουν δηλωμένη ημερομηνία λήξης" }));

    if (lockedTotal > 0) {
      var p = el("section", "premium-band");
      var txt = el("div", "premium-band-text");
      txt.appendChild(el("span", "premium-badge", "Premium"));
      txt.appendChild(el("h2", null, "Όλες οι κορυφαίες, όχι μόνο οι πρώτες 5."));
      txt.appendChild(el("p", null, "Σήμερα υπάρχουν " + plural(lockedTotal, "ακόμη κορυφαία προσφορά", "ακόμη κορυφαίες προσφορές") +
        " στις λίστες μας. Με το Premium θα τις βλέπεις όλες, μαζί με ιστορικό τιμών, αγαπημένα και ειδοποιήσεις όταν πέφτει μια τιμή."));
      txt.appendChild(el("p", "premium-soon", "Δωρεάν Premium πρόσβαση · ανοίγει σύντομα"));
      p.appendChild(txt);
      var ul = el("ul", "premium-list");
      ["Και οι 15 καλύτερες σε κάθε κατηγορία", "Ιστορικό τιμών από τις δικές μας καταγραφές", "Αγαπημένα και λίστα παρακολούθησης", "Ειδοποίηση όταν πέφτει πραγματικά μια τιμή"]
        .forEach(function (s) { ul.appendChild(el("li", null, s)); });
      p.appendChild(ul);
      out.push(p);
    }
    return out;
  }

  function viewCategory(cat) {
    var i = state.cats.indexOf(cat);
    var bits = [cat.stats.topCount + " κορυφαίες"];
    if (cat.stats.best) bits.push("έως -" + cat.stats.best + "%");
    if (cat.subcategories.length) bits.push(plural(cat.subcategories.length, "υποκατηγορία", "υποκατηγορίες"));
    var out = [hero({ icon: cat.name, hue: cat.hue, kicker: "Κατηγορία", title: cat.name, sub: bits.join(" · ") })];

    var top = el("section", "top-block");
    top.style.setProperty("--c", cat.hue);
    var th = el("div", "rail-head");
    var h = el("h2", "rail-title");
    h.appendChild(el("span", null, "Οι κορυφαίες της κατηγορίας"));
    th.appendChild(h);
    top.appendChild(th);
    var g = grid(deals(cat.top), cat.locked);
    if (g) top.appendChild(g);
    out.push(top);

    cat.subcategories.forEach(function (s) {
      out.push(rail(s.name, deals(s.top), {
        hue: cat.hue, locked: s.locked,
        sub: (s.top.length + s.locked) + " κορυφαίες",
        more: { href: hrefOf(cat, s), label: "Άνοιγμα" }
      }));
    });

    var prev = state.cats[i - 1], next = state.cats[i + 1];
    out.push(pager(prev && { href: hrefOf(prev), name: prev.name }, next && { href: hrefOf(next), name: next.name }));
    return out;
  }

  function viewSub(cat, sub) {
    var j = cat.subcategories.indexOf(sub);
    var list = deals(sub.top);
    var best = list.reduce(function (m, d) { return Math.max(m, d.drop || 0); }, 0);
    var out = [hero({
      icon: cat.name, hue: cat.hue, kicker: cat.name, kickerHref: hrefOf(cat), title: sub.name,
      sub: (list.length + sub.locked) + " κορυφαίες" + (best ? " · έως -" + best + "%" : "")
    })];
    var g = grid(list, sub.locked);
    if (g) out.push(g);

    var others = cat.subcategories.filter(function (s) { return s !== sub; });
    if (others.length) {
      var box = el("section", "others");
      box.appendChild(el("h2", "section-title", "Άλλες υποκατηγορίες στην κατηγορία " + cat.name));
      var wrap = el("div", "other-links");
      wrap.appendChild(link(hrefOf(cat), "pill strong", "Όλη η κατηγορία"));
      others.forEach(function (s) {
        var a = link(hrefOf(cat, s), "pill", s.name);
        a.appendChild(el("span", "n", String(s.top.length + s.locked)));
        wrap.appendChild(a);
      });
      box.appendChild(wrap);
      out.push(box);
    }
    var prev = cat.subcategories[j - 1], next = cat.subcategories[j + 1];
    out.push(pager(
      prev ? { href: hrefOf(cat, prev), name: prev.name } : { href: hrefOf(cat), name: "Όλη η κατηγορία" },
      next ? { href: hrefOf(cat, next), name: next.name } : null
    ));
    return out;
  }

  function viewSearch(q) {
    var words = fold(q).split(/\s+/).filter(Boolean);
    var out = [hero({ kicker: "Αναζήτηση", title: q ? "«" + q + "»" : "Τι ψάχνεις;" })];
    if (!words.length) {
      out.push(el("p", "hint", "Γράψε ένα προϊόν, μια υπηρεσία ή ένα κατάστημα στο πεδίο αναζήτησης."));
      return out;
    }
    var catHits = [];
    state.cats.forEach(function (c) {
      if (words.every(function (w) { return fold(c.name).indexOf(w) >= 0; })) catHits.push({ href: hrefOf(c), name: c.name });
      c.subcategories.forEach(function (s) {
        if (words.every(function (w) { return fold(s.name).indexOf(w) >= 0; })) catHits.push({ href: hrefOf(c, s), name: c.name + " › " + s.name });
      });
    });
    if (catHits.length) {
      var wrap = el("div", "other-links");
      catHits.forEach(function (h) { wrap.appendChild(link(h.href, "pill", h.name)); });
      out.push(wrap);
    }
    var hits = sorted(allDeals().filter(function (d) {
      var text = fold([d.title, d.shop, d.category, d.subcategory].join(" "));
      return words.every(function (w) { return text.indexOf(w) >= 0; });
    }));
    out.push(el("p", "hint", hits.length
      ? plural(hits.length, "προσφορά", "προσφορές") + " στις δωρεάν λίστες της ημέρας."
      : "Καμία προσφορά στις δωρεάν λίστες της ημέρας δεν ταιριάζει. Δοκίμασε πιο γενική λέξη ή διάλεξε κατηγορία."));
    var g = grid(hits, 0);
    if (g) out.push(g);
    return out;
  }

  function viewMissing() {
    var out = [hero({ title: "Δεν βρέθηκε αυτή η σελίδα", sub: "Η κατηγορία μπορεί να μην έχει προσφορές σήμερα." })];
    var back = el("p", "missing");
    back.appendChild(link("#/", "pill strong", "‹ Αρχική"));
    out.push(back);
    return out;
  }

  // ---------- navigation chrome ----------
  function crumbs(cat, sub, search) {
    var box = $("crumbs");
    var items = [];
    var add = function (node, current) {
      var li = el("li");
      if (current) node.setAttribute("aria-current", "page");
      li.appendChild(node);
      items.push(li);
    };
    if (search) {
      add(link("#/", "crumb", "Αρχική"));
      add(el("span", "crumb here", "Αναζήτηση"), true);
    } else if (!cat) {
      add(el("span", "crumb here", "Αρχική"), true);
    } else {
      add(link("#/", "crumb", "Αρχική"));
      if (!sub) add(el("span", "crumb here", cat.name), true);
      else {
        add(link(hrefOf(cat), "crumb", cat.name));
        add(el("span", "crumb here", sub.name), true);
      }
    }
    box.replaceChildren.apply(box, items);
  }

  function pills(cat, sub) {
    var box = $("pills");
    var items = [];
    var make = function (href, text, active, n, iconName, hue) {
      var a = link(href, "pill" + (active ? " on" : ""));
      a.setAttribute("role", "listitem");
      if (hue) a.style.setProperty("--c", hue);
      if (iconName) a.appendChild(icon(iconName, "ico xs"));
      a.appendChild(el("span", null, text));
      if (n !== null && n !== undefined) a.appendChild(el("span", "n", String(n)));
      if (active) a.setAttribute("aria-current", "page");
      items.push(a);
    };
    if (!cat) {
      state.cats.forEach(function (c) { make(hrefOf(c), c.name, false, null, c.name, c.hue); });
      box.className = "pills cats";
    } else {
      make(hrefOf(cat), "Όλες", !sub, null, null, cat.hue);
      cat.subcategories.forEach(function (s) { make(hrefOf(cat, s), s.name, s === sub, s.top.length + s.locked, null, cat.hue); });
      box.className = "pills subs";
    }
    box.replaceChildren.apply(box, items);
    var on = box.querySelector(".on");
    box.scrollLeft = on ? on.offsetLeft - (box.clientWidth - on.offsetWidth) / 2 : 0;
    $("bar").style.setProperty("--c", cat ? cat.hue : "#173f30");
  }

  function buildMenu() {
    var g = $("menu-grid");
    state.cats.forEach(function (c) {
      var col = el("section", "menu-col");
      col.style.setProperty("--c", c.hue);
      var head = link(hrefOf(c), "menu-cat");
      head.appendChild(icon(c.name, "ico sm"));
      var t = el("span", "menu-cat-text");
      t.appendChild(el("strong", null, c.name));
      t.appendChild(el("small", null, c.stats.topCount + " κορυφαίες"));
      head.appendChild(t);
      col.appendChild(head);
      if (c.subcategories.length) {
        var ul = el("ul", "menu-subs");
        c.subcategories.forEach(function (s) {
          var li = el("li");
          var a = link(hrefOf(c, s), "menu-sub", s.name);
          a.appendChild(el("span", "n", String(s.top.length + s.locked)));
          li.appendChild(a);
          ul.appendChild(li);
        });
        col.appendChild(ul);
      }
      g.appendChild(col);
    });
    var dlg = $("menu");
    var open = function () {
      if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
      var cur = g.querySelector('[aria-current="page"]') || g.querySelector("a");
      if (cur) cur.focus();
    };
    g.addEventListener("click", function (e) { if (e.target.closest("a")) dlg.close(); });
    $("menu-btn").addEventListener("click", open);
    $("tab-cats").addEventListener("click", open);
    $("menu-close").addEventListener("click", function () { dlg.close(); });
    dlg.addEventListener("click", function (e) { if (e.target === dlg) dlg.close(); });
  }

  function markMenu() {
    var here = location.hash || "#/";
    Array.prototype.forEach.call(document.querySelectorAll("#menu-grid a"), function (a) {
      if (a.getAttribute("href") === here) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
  }

  function markTabs(kind) {
    Array.prototype.forEach.call(document.querySelectorAll(".tabbar [data-tab]"), function (t) {
      var on = t.dataset.tab === kind;
      t.classList.toggle("on", on);
      if (t.tagName === "A") { if (on) t.setAttribute("aria-current", "page"); else t.removeAttribute("aria-current"); }
    });
  }

  // ---------- router ----------
  function parse() {
    var raw = (location.hash || "").replace(/^#\/?/, "");
    var qpos = raw.indexOf("?");
    var path = qpos >= 0 ? raw.slice(0, qpos) : raw;
    var query = qpos >= 0 ? raw.slice(qpos + 1) : "";
    var q = "";
    query.split("&").forEach(function (kv) {
      var p = kv.split("=");
      if (p[0] === "q") { try { q = decodeURIComponent((p[1] || "").replace(/\+/g, " ")); } catch (e) { q = ""; } }
    });
    return { parts: path.split("/").filter(Boolean), q: q.trim() };
  }

  function route() {
    var r = parse();
    var view = $("view");
    var blocks, cat = null, sub = null, kind = "home";
    if (r.parts[0] === "anazitisi") {
      kind = "search";
      blocks = viewSearch(r.q);
      $("q").value = r.q;
    } else {
      cat = r.parts[0] ? state.bySlug[r.parts[0]] : null;
      if (cat && r.parts[1]) {
        sub = cat.subBySlug[r.parts[1]] || null;
        if (!sub) cat = null;
      }
      var missing = r.parts.length && !cat;
      kind = missing || cat ? "cat" : "home";
      blocks = missing ? viewMissing() : !cat ? viewHome() : sub ? viewSub(cat, sub) : viewCategory(cat);
    }
    view.replaceChildren.apply(view, blocks.filter(Boolean));
    crumbs(cat, sub, kind === "search");
    pills(cat, sub);
    markMenu();
    markTabs(kind);
    document.title = (kind === "search" ? "Αναζήτηση" : sub ? sub.name + " · " + cat.name : cat ? cat.name : "Prosfores") +
      (kind === "home" ? " — Λιγότερο ψάξιμο. Περισσότερη αξία." : " — Prosfores");
  }

  var lastHash = null;
  function onHash() {
    if (lastHash !== null) scrollMemory[lastHash] = window.pageYOffset;
    var here = location.hash || "#/";
    route();
    var title = $("view-title");
    if (jumpToTop || !(here in scrollMemory)) {
      window.scrollTo(0, lastHash === null ? window.pageYOffset : 0);
    } else {
      window.scrollTo(0, scrollMemory[here]);
    }
    if (lastHash !== null && title) title.focus({ preventScroll: true });
    jumpToTop = false;
    lastHash = here;
  }

  // ---------- data ----------
  function ordered(lists, tree) {
    var byName = {};
    lists.forEach(function (c) { if (c && c.name && c.top) byName[c.name] = c; });
    var used = {};
    var unique = function (slug) {
      var s = slug, k = 2;
      while (used[s]) s = slug + "-" + k++;
      used[s] = 1;
      return s;
    };
    return Object.keys(tree).filter(function (name) { return byName[name]; }).map(function (name) {
      var c = byName[name];
      var subs = {};
      (c.subcategories || []).forEach(function (s) { if ((s.top && s.top.length) || s.locked) subs[s.name] = s; });
      var subSlugs = {};
      var cat = {
        name: name,
        slug: unique(slugify(name)),
        hue: HUES[name] || "#4b5257",
        top: c.top,
        locked: c.locked || 0,
        subBySlug: {},
        subcategories: Object.keys(tree[name]).filter(function (s) { return subs[s]; }).map(function (s) {
          var base = slugify(s), sl = base, k = 2;
          while (subSlugs[sl]) sl = base + "-" + k++;
          subSlugs[sl] = 1;
          return { name: s, slug: sl, top: subs[s].top || [], locked: subs[s].locked || 0 };
        })
      };
      cat.subcategories.forEach(function (s) { cat.subBySlug[s.slug] = s; });
      return cat;
    });
  }

  function start(data, tree) {
    (data.deals || []).forEach(function (d) {
      if (d && d.id && d.title && d.price != null) state.byId[d.id] = d;
    });
    state.updated = data.updated || null;
    if (data.stats) {
      state.freeN = data.stats.free_n || state.freeN;
      state.topN = data.stats.top_n || state.topN;
    }
    state.cats = ordered(data.lists || [], tree || {});
    state.cats.forEach(function (c) {
      c.stats = catStats(c);
      state.bySlug[c.slug] = c;
    });
    var when = data.updated ? fmtDateTime(data.updated) : "—";
    var srcOk = (data.sources || []).filter(function (s) { return s.ok; }).length;
    $("foot-date").textContent = "Τελευταία ενημέρωση: " + when +
      (data.stats ? " · " + data.stats.found + " προσφορές από " + plural(srcOk, "πηγή", "πηγές") + " ελέγχθηκαν" : "");
    buildMenu();
    if ("scrollRestoration" in history) history.scrollRestoration = "manual";
    window.addEventListener("hashchange", onHash);
    onHash();
  }

  $("sort").addEventListener("change", function (e) {
    state.sort = e.target.value;
    var y = window.pageYOffset;
    route();
    window.scrollTo(0, y);
  });

  $("search-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var q = $("q").value.trim();
    jumpToTop = true;
    location.hash = "#/anazitisi" + (q ? "?q=" + encodeURIComponent(q) : "");
    $("q").blur();
  });

  var info = $("ref-info");
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-ref-info]")) {
      if (typeof info.showModal === "function") info.showModal(); else info.setAttribute("open", "");
    }
  });
  $("ref-close").addEventListener("click", function () { info.close(); });
  info.addEventListener("click", function (e) { if (e.target === info) info.close(); });

  function getJSON(path) {
    return fetch(path, { cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error(path + " " + r.status);
      return r.json();
    });
  }

  Promise.all([getJSON("data/deals.json"), getJSON("data/tree.json")])
    .then(function (res) { start(res[0], res[1]); })
    .catch(function () {
      var view = $("view");
      var box = el("div", "error-state");
      box.appendChild(el("h1", null, "Δεν φόρτωσαν οι προσφορές"));
      box.appendChild(el("p", null, "Έλεγξε τη σύνδεσή σου και δοκίμασε ξανά."));
      var b = el("button", "btn", "Δοκίμασε ξανά");
      b.type = "button";
      b.addEventListener("click", function () { location.reload(); });
      box.appendChild(b);
      view.replaceChildren(box);
    });
})();
