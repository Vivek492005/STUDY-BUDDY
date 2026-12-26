/* Honest progress for resume uploads to /analyze.
 *
 * /analyze is one synchronous request: the server parses and scores the
 * resume before it answers. The browser therefore knows exactly three
 * things, and this module shows only those:
 *   01 upload  - real bytes sent (XHR upload progress; fetch has none)
 *   02 read    - upload finished, server working; shown as elapsed seconds,
 *                because the server reports no sub-steps
 *   03 done    - the server answered
 * It never advances a step on a timer. Markup contract (any page):
 *   <li data-stage="upload|read|done" data-state="wait" data-say="...">
 *     ... <i data-stage-bar></i> ... <span data-stage-val>-</span></li>
 *   <p data-stage-live role="status"></p>   (one per root, screen readers)
 */
(function () {
  'use strict';

  var ORDER = ['upload', 'read', 'done'];
  var DASH = '\u2014';

  function view(root) {
    var items = {};
    root.querySelectorAll('[data-stage]').forEach(function (li) {
      items[li.getAttribute('data-stage')] = li;
    });
    var live = root.querySelector('[data-stage-live]');
    var current = null;
    var tick = null;

    function part(name, sel) { return items[name] ? items[name].querySelector(sel) : null; }
    function val(name, text) { var el = part(name, '[data-stage-val]'); if (el) el.textContent = text; }
    function bar(name, pct) { var el = part(name, '[data-stage-bar]'); if (el) el.style.width = pct + '%'; }
    function stopTick() { if (tick) { clearInterval(tick); tick = null; } }

    // Mark every stage before `name` done, `name` current, the rest waiting.
    // Announce only when the stage changes, not on every percent.
    function go(name, finished) {
      if (current === name && !finished) return;
      current = name;
      var passed = true;
      ORDER.forEach(function (n) {
        var li = items[n];
        if (!li) return;
        if (n === name) {
          li.setAttribute('data-state', finished ? 'done' : 'now');
          li.setAttribute('aria-current', 'step');
          passed = false;
        } else {
          li.setAttribute('data-state', passed ? 'done' : 'wait');
          li.removeAttribute('aria-current');
        }
      });
      if (live && items[name]) live.textContent = items[name].getAttribute('data-say') || '';
    }

    return {
      reset: function () {
        stopTick();
        current = null;
        ORDER.forEach(function (n) {
          if (!items[n]) return;
          items[n].setAttribute('data-state', 'wait');
          items[n].removeAttribute('aria-current');
          val(n, DASH);
        });
        bar('upload', 0);
        if (live) live.textContent = '';
      },
      upload: function (pct) {
        go('upload');
        val('upload', pct + '%');
        bar('upload', pct);
      },
      read: function () {
        if (current === 'read' || current === 'done') return;
        val('upload', '100%');
        bar('upload', 100);
        go('read');
        var started = Date.now();
        val('read', '0 s');
        stopTick();
        tick = setInterval(function () {
          val('read', Math.floor((Date.now() - started) / 1000) + ' s');
        }, 1000);
      },
      done: function (text) {
        stopTick();
        val('upload', '100%');
        bar('upload', 100);
        val('done', text || 'Ready');
        go('done', true);
      },
      stop: stopTick
    };
  }

  // POST the form data with XHR so upload progress is real. Resolves (never
  // rejects) with {ok, status, data, aborted, network}; `abort()` stops it.
  function send(opts) {
    var xhr = new XMLHttpRequest();
    var v = opts.view;
    var promise = new Promise(function (resolve) {
      function finish(extra) {
        v.stop();
        var data = null;
        try { data = JSON.parse(xhr.responseText); } catch (_) { /* HTML error page */ }
        resolve(Object.assign({
          ok: xhr.status >= 200 && xhr.status < 300,
          status: xhr.status,
          data: data
        }, extra || {}));
      }
      xhr.open('POST', opts.url);
      xhr.setRequestHeader('Accept', 'application/json');
      Object.keys(opts.headers || {}).forEach(function (k) {
        xhr.setRequestHeader(k, opts.headers[k]);
      });
      xhr.upload.addEventListener('progress', function (e) {
        if (e.lengthComputable && e.total) v.upload(Math.round((e.loaded / e.total) * 100));
      });
      xhr.upload.addEventListener('load', function () { v.read(); });
      xhr.addEventListener('load', function () { finish(); });
      xhr.addEventListener('error', function () { finish({ ok: false, network: true }); });
      xhr.addEventListener('abort', function () { finish({ ok: false, aborted: true }); });
      v.reset();
      v.upload(0);
      xhr.send(opts.formData);
    });
    return { promise: promise, abort: function () { xhr.abort(); } };
  }

  // One wording for failures, shared by every upload page.
  function errorText(res, fallback) {
    if (res.network) return 'Network error. Check your connection and try again.';
    if (res.status === 413) return 'That file is too large. The limit is 5 MB.';
    if (res.status === 429) return 'Too many checks in the last hour. Please try again later.';
    return (res.data && res.data.error) || fallback;
  }

  window.SBStages = { view: view, send: send, errorText: errorText, MAX_BYTES: 5 * 1024 * 1024 };
})();
