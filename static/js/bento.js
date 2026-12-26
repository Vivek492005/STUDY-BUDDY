/* bento.js — shared motion/interaction layer for the dark bento theme.
 *
 * Progressive enhancement ONLY: no layout, content, or app behavior depends
 * on this file. Every effect is gated on prefers-reduced-motion and degrades
 * to fully-visible static content when JS is disabled or motion is reduced.
 */
(function () {
  'use strict';

  var reduce = window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
    : false;
  var finePointer = window.matchMedia
    ? window.matchMedia('(pointer: fine)').matches
    : true;

  /* 1. Cursor-tracked sheen on bento cards.
     Delegated pointermove, rAF-throttled; sets --mx/--my consumed by
     bento.css ::before. Skipped on touch / reduced motion. */
  if (!reduce && finePointer) {
    var sheenQueued = false;
    var lastEvent = null;
    document.addEventListener('pointermove', function (e) {
      lastEvent = e;
      if (sheenQueued) return;
      sheenQueued = true;
      requestAnimationFrame(function () {
        sheenQueued = false;
        if (!lastEvent || !lastEvent.target || !lastEvent.target.closest) return;
        var card = lastEvent.target.closest('.b-card');
        if (!card) return;
        var r = card.getBoundingClientRect();
        if (r.width === 0) return;
        card.style.setProperty('--mx', (((lastEvent.clientX - r.left) / r.width) * 100).toFixed(1) + '%');
        card.style.setProperty('--my', (((lastEvent.clientY - r.top) / r.height) * 100).toFixed(1) + '%');
      });
    }, { passive: true });
  }

  /* 2. Scroll reveals: .b-reveal is visible by default (audit A7). Only
     sections that start below the fold get .sb-pending (hidden) and gain
     .in as they scroll in. No IO or reduced motion: nothing is hidden.
     Cards that page scripts add later stay visible too. */
  if ('IntersectionObserver' in window && !reduce) {
    var fold = window.innerHeight || document.documentElement.clientHeight;
    var pending = [];
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) {
          en.target.classList.add('in');
          io.unobserve(en.target);
        }
      });
    }, { threshold: 0 });
    document.querySelectorAll('.b-reveal:not(.in)').forEach(function (el) {
      if (el.getBoundingClientRect().top < fold) return;
      el.classList.add('sb-pending');
      pending.push(el);
      io.observe(el);
    });
    /* A jump (End key, anchor link, scrollbar drag) can carry a section
       from below the viewport to above it between two frames, so the
       observer never sees it intersect and it would stay hidden. On
       scroll, reveal anything on screen or already scrolled past.
       Same logic as kinetic.js (.sb-reveal). */
    if (pending.length) {
      var sweepQueued = false;
      var sweep = function () {
        sweepQueued = false;
        var h = window.innerHeight;
        pending = pending.filter(function (el) {
          if (el.classList.contains('in')) return false;
          if (el.getBoundingClientRect().top >= h) return true;
          el.classList.add('in');
          io.unobserve(el);
          return false;
        });
        if (!pending.length) window.removeEventListener('scroll', onRevealScroll);
      };
      var onRevealScroll = function () {
        if (!sweepQueued) { sweepQueued = true; requestAnimationFrame(sweep); }
      };
      window.addEventListener('scroll', onRevealScroll, { passive: true });
    }
  }

  /* 3. Animated stat counters: .b-stat-num[data-count].
     Final value is already in the markup (server-rendered); JS counts up
     to it. Runs once when visible. */
  function countUp(el) {
    var target = parseInt(el.getAttribute('data-count'), 10);
    if (isNaN(target)) return;
    if (reduce) {
      el.textContent = String(target);
      return;
    }
    var t0 = null;
    var dur = 1200;
    function step(t) {
      if (!t0) t0 = t;
      var p = Math.min((t - t0) / dur, 1);
      el.textContent = String(Math.round(target * (1 - Math.pow(1 - p, 3))));
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }
  var counters = document.querySelectorAll('.b-stat-num[data-count]');
  if ('IntersectionObserver' in window && !reduce) {
    var so = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) {
          countUp(en.target);
          so.unobserve(en.target);
        }
      });
    }, { threshold: 0.5 });
    counters.forEach(function (el) { so.observe(el); });
  } else {
    counters.forEach(countUp);
  }

  /* 4. Marquee / ticker: pause when scrolled out of view (CSS :hover /
     :focus-within already pause on interaction). Saves CPU on long pages. */
  var streams = document.querySelectorAll('.b-marquee, .b-ticker');
  if ('IntersectionObserver' in window && streams.length) {
    var mo = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        en.target.classList.toggle('is-paused', !en.isIntersecting);
      });
    }, { threshold: 0 });
    streams.forEach(function (el) { mo.observe(el); });
  }

  /* 5. Magnetic CTA buttons: subtle pull toward the cursor (max 12px),
     transform-only. Desktop pointers only, never moves the button away
     from the click point. */
  if (!reduce && finePointer) {
    document.querySelectorAll('.b-magnet').forEach(function (btn) {
      btn.addEventListener('pointermove', function (e) {
        var r = btn.getBoundingClientRect();
        var dx = e.clientX - (r.left + r.width / 2);
        var dy = e.clientY - (r.top + r.height / 2);
        var dist = Math.sqrt(dx * dx + dy * dy);
        var R = 12;
        if (dist < 90 && dist > 0) {
          var pull = Math.min(R, (dist / 90) * R);
          btn.style.transform =
            'translate(' + ((dx / dist) * pull).toFixed(1) + 'px,' + ((dy / dist) * pull).toFixed(1) + 'px)';
        } else {
          btn.style.transform = '';
        }
      });
      btn.addEventListener('pointerleave', function () {
        btn.style.transform = '';
      });
    });
  }

  /* 6. Scroll-progress hairline: [data-scroll-progress] gets scaleX
     updated on scroll (rAF-throttled, passive). */
  var prog = document.querySelector('[data-scroll-progress]');
  if (prog) {
    var ticking = false;
    function update() {
      ticking = false;
      var h = document.documentElement;
      var max = h.scrollHeight - h.clientHeight;
      var p = max > 0 ? h.scrollTop / max : 0;
      prog.style.transform = 'scaleX(' + p.toFixed(4) + ')';
    }
    window.addEventListener('scroll', function () {
      if (!ticking) {
        ticking = true;
        requestAnimationFrame(update);
      }
    }, { passive: true });
    update();
  }
})();

/* Company logo fallback: swap a broken logo <img> for a letter avatar.
   Called via onerror from templates (global by design). */
window.logoFallback = function (img, name) {
  var d = document.createElement('div');
  d.className = 'logo-fallback';
  d.setAttribute('aria-hidden', 'true');
  d.textContent = (name || '?').trim().charAt(0).toUpperCase();
  img.replaceWith(d);
};

/* Shared dropdown nav: full-screen mobile menu (<=1024px), accordion
   dropdowns inside it, and Escape-to-close for keyboard users. Desktop
   hover/focus-within is pure CSS. */
(function () {
  var toggle = document.querySelector('.b-nav-toggle');
  var menu = document.getElementById('b-nav-menu');
  var header = toggle ? toggle.closest('.b-nav') : null;
  /* Must match the CSS breakpoint where the hamburger appears (bento.css
     and kinetic.css, 1024px). It used to say 900px, so from 901-1024px
     the menu opened but its Practice/Learn/Research lists never did. */
  var mobileMq = window.matchMedia('(max-width: 1024px)');
  function isMobile() { return mobileMq.matches; }

  function isOpen() { return !!menu && menu.classList.contains('b-open'); }
  /* While the menu is open, everything outside the header is inert: no
     clicks, no Tab stops, hidden from screen readers. Only elements this
     script marked are restored, so other inert regions stay as they were. */
  function setPageInert(on) {
    Array.prototype.forEach.call(document.body.children, function (el) {
      if (el === header || el.contains(header) || /^(SCRIPT|STYLE|LINK|TEMPLATE|NOSCRIPT)$/.test(el.tagName)) return;
      if (on && !el.hasAttribute('inert')) {
        el.setAttribute('inert', '');
        el.setAttribute('data-sb-menu-inert', '');
      } else if (!on && el.hasAttribute('data-sb-menu-inert')) {
        el.removeAttribute('inert');
        el.removeAttribute('data-sb-menu-inert');
      }
    });
  }
  function setOpen(open, returnFocus) {
    if (!toggle || !menu || open === isOpen()) return;
    if (open && header) {
      var bottom = Math.max(0, Math.round(header.getBoundingClientRect().bottom));
      document.documentElement.style.setProperty('--sb-menu-top', bottom + 'px');
    }
    menu.classList.toggle('b-open', open);
    toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    document.documentElement.classList.toggle('sb-menu-open', open);
    if (header) setPageInert(open);
    if (!open && returnFocus) toggle.focus();
  }

  if (toggle && menu) {
    toggle.addEventListener('click', function () { setOpen(!isOpen(), false); });
    document.addEventListener('keydown', function (e) {
      if ((e.key === 'Escape' || e.key === 'Esc') && isOpen()) setOpen(false, true);
    });
    /* Rotating a tablet past 1024px shows the desktop bar: drop the menu
       so the page is not left scroll-locked and inert. */
    var onBreakpoint = function (e) { if (!e.matches) setOpen(false, false); };
    if (mobileMq.addEventListener) mobileMq.addEventListener('change', onBreakpoint);
    else if (mobileMq.addListener) mobileMq.addListener(onBreakpoint);
    /* Back/forward cache can restore a page with the menu still open. */
    window.addEventListener('pageshow', function (e) { if (e.persisted) setOpen(false, false); });
  }

  document.querySelectorAll('.b-dropdown').forEach(function (dd) {
    var btn = dd.querySelector('.b-dropbtn');
    if (!btn) return;
    btn.addEventListener('click', function () {
      if (isMobile()) {
        var open = dd.classList.toggle('b-open');
        btn.setAttribute('aria-expanded', open ? 'true' : 'false');
      }
    });
    dd.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' || e.key === 'Esc') {
        /* First Escape closes an open accordion; the next one closes the
           whole mobile menu (the document listener above). */
        if (dd.classList.contains('b-open')) e.stopPropagation();
        dd.classList.remove('b-open');
        btn.setAttribute('aria-expanded', 'false');
        if (document.activeElement && dd.contains(document.activeElement)) {
          btn.focus();
        }
      }
    });
  });
})();

/* Hero first-impression: ring draw + count-up + subtle parallax.
   Respects prefers-reduced-motion (static final state). */
(function () {
  var hero = document.querySelector('.b-hero-visual');
  if (!hero) return;
  var reduce = window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)').matches : false;
  var num = hero.querySelector('.b-ring-num');
  var fg = hero.querySelector('.b-ring-fg');
  var TARGET = 85, C = 326.7, FINAL_OFF = (C * (1 - TARGET / 100)).toFixed(1);
  if (reduce) return; /* static final state already in markup */
  if (num) num.textContent = '0';
  if (fg) fg.style.strokeDashoffset = C.toFixed(1);
  var started = false;
  function play() {
    if (started) return; started = true;
    var t0 = null, dur = 1500;
    function step(ts) {
      if (!t0) t0 = ts;
      var p = Math.min((ts - t0) / dur, 1);
      var e = 1 - Math.pow(1 - p, 3);
      if (num) num.textContent = String(Math.round(TARGET * e));
      if (fg) fg.style.strokeDashoffset = (C - (C - FINAL_OFF) * e).toFixed(1);
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }
  if ('IntersectionObserver' in window) {
    var ob = new IntersectionObserver(function (es) {
      es.forEach(function (en) { if (en.isIntersecting) { play(); ob.disconnect(); } });
    }, { threshold: 0.3 });
    ob.observe(hero);
  } else { play(); }
  /* Gentle parallax on fine pointers only */
  var card = hero.closest('.b-card--hero');
  var finePointer = window.matchMedia
    ? window.matchMedia('(pointer: fine)').matches : false;
  if (card && finePointer) {
    card.addEventListener('pointermove', function (ev) {
      var r = card.getBoundingClientRect();
      var x = (ev.clientX - r.left) / r.width - 0.5;
      var y = (ev.clientY - r.top) / r.height - 0.5;
      hero.style.transform = 'translate(' + (x * 14).toFixed(1) + 'px,' + (y * 14).toFixed(1) + 'px)';
    });
    card.addEventListener('pointerleave', function () { hero.style.transform = ''; });
  }
})();
