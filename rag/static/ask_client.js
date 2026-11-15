/* window.WWAsk: the one reader of the ask endpoint's event stream, shared by the Ask page and Main's Q&A.
   WWAsk.stream(body, on, opts) -> Promise
     POSTs body as JSON to /api/ask (opts.url overrides it; opts.signal cancels) and calls on[event](data) for each
     frame: sources, more_sources, delta, chart, tests, cached, error, done. Events without a handler are skipped.
     Resolves when the stream ends. Rejects on a non-OK response (Error with the response's detail or "HTTP <status>",
     plus .status and .detail), a network failure or abort, a frame whose data is not JSON, or a handler that throws.
   WWAsk.withContext(question, settings) -> the question with the sim settings as a short context suffix,
     at most 2000 characters (the question is cut, never the context); the question unchanged without settings. */
(function () {
  "use strict";
  var ENDPOINT = "/api/ask", MAX_QUESTION = 2000;

  function stream(body, on, opts) {
    on = on || {}; opts = opts || {};
    return fetch(opts.url || ENDPOINT, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body), signal: opts.signal })
      .then(function (res) {
        if (!res.ok) {
          return res.json().catch(function () { return {}; }).then(function (j) {
            var detail = j ? j.detail : undefined, err = new Error(detail || "HTTP " + res.status);
            err.status = res.status; err.detail = detail;
            throw err;
          });
        }
        var reader = res.body.getReader(), dec = new TextDecoder(), buf = "";
        function frame(raw) {   // the event name is the "event:" line; the data is the first "data:" line, as JSON
          var ev = /^event: (.*)$/m.exec(raw), dm = /^data: (.*)$/m.exec(raw);
          var name = ev ? ev[1] : undefined, data = JSON.parse(dm ? dm[1] : "null");
          if (name && Object.prototype.hasOwnProperty.call(on, name) && typeof on[name] === "function") on[name](data);
        }
        function pump() {
          return reader.read().then(function (r) {
            if (r.done) return;
            buf += dec.decode(r.value, { stream: true });
            var i;
            while ((i = buf.indexOf("\n\n")) >= 0) {
              var raw = buf.slice(0, i); buf = buf.slice(i + 2);
              frame(raw);
            }
            return pump();
          });
        }
        return pump();
      });
  }

  function withContext(question, settings) {
    if (!settings || typeof settings !== "object") return question;
    var d = settings.devices && typeof settings.devices === "object" ? settings.devices : settings;   // pre-SA-10: flat {fan_on, ext}
    var x = d.ext, parts = [settings.env === "moon"
      ? "Moon base habitat atmosphere: 30% O2 at 70.3 kPa (10.2 psi), NASA's planned lunar cabin; the fire scenario uses the Mir Kvant-1 oxygen-candle fire geometry"
      : "Mir Kvant-1 oxygen-candle fire simulation"];
    // the nozzle as a point (no preset ids: the agent chooses points, rag/goal_a.py)
    var at = x && Array.isArray(x.xyz) ? "(" + x.xyz.map(function (v) { return (+v).toFixed(2); }).join(", ") + ") m" + (x.aim ? " aim " + x.aim : "")
      : x && window.SimState && SimState.nozzleText ? SimState.nozzleText(x) : null;
    parts.push(x && (x.position || at)
      ? "fixed nozzle at " + (at || "a point") + ", " + (x.agent || "CO2") + " " + (x.flow_l_s != null ? x.flow_l_s : 20) + " L/s"
      : "no extinguisher");
    parts.push("cabin fan " + (d.fan_on === false ? "off" : "on"));
    var suffix = " [Context: " + parts.join("; ") + "]";
    return String(question).slice(0, Math.max(0, MAX_QUESTION - suffix.length)) + suffix;
  }

  window.WWAsk = { stream: stream, withContext: withContext };
})();
