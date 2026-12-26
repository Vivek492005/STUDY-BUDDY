/* kinetic.js — Study-Buddy V2 motion layer.
 * Progressive enhancement ONLY: content is fully visible without JS.
 * - .sb-reveal sections that start below the fold get .sb-pending (hidden)
 *   and gain .in via IntersectionObserver as they scroll in (once).
 *   Sections already on screen at load are never hidden (audit A7).
 * - .sb-mask headlines animate in pure CSS (kinetic.css), no JS needed.
 * - Decorative outline words drift subtly on scroll (rAF-throttled).
 * - Everything is disabled under prefers-reduced-motion.
 * No layout, content, or form behaviour depends on this file.
 */
(function () {
  'use strict';
  var reduce = window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
    : false;
  if (reduce) return;

  if ('IntersectionObserver' in window) {
    var fold = window.innerHeight || document.documentElement.clientHeight;
    var pending = [];
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add('in'); io.unobserve(en.target); }
      });
    }, { threshold: 0 });
    document.querySelectorAll('.sb-reveal:not(.in)').forEach(function (el) {
      if (el.getBoundingClientRect().top < fold) return;   /* on screen: leave visible */
      el.classList.add('sb-pending');
      pending.push(el);
      io.observe(el);
    });
    /* A jump (End key, anchor link, scrollbar drag) can carry a section
       past the viewport between two frames without the observer seeing
       it; reveal anything on screen or scrolled past. Same as bento.js. */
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

  /* Subtle scroll drift for decorative outline words only. */
  var driftEls = document.querySelectorAll('[data-sb-drift]');
  if (!driftEls.length || !('requestAnimationFrame' in window)) return;
  var ticking = false;
  function update() {
    ticking = false;
    var y = window.scrollY || 0;
    driftEls.forEach(function (el) {
      var speed = parseFloat(el.getAttribute('data-sb-drift')) || 0.03;
      el.style.transform = 'translateX(' + (y * speed).toFixed(1) + 'px)';
    });
  }
  window.addEventListener('scroll', function () {
    if (!ticking) { ticking = true; requestAnimationFrame(update); }
  }, { passive: true });
  update();
})();
