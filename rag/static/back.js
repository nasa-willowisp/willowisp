// A small "back to your question" button in the bottom-left corner of every page after a question was asked.
// Ask saves the last question (localStorage "ww-last-q"); the button reopens Ask with ?ask=..., which asks it again,
// and a question asked before is replayed from the answer cache, so it comes back at once.
(function () {
  let last = null;
  try { last = JSON.parse(localStorage.getItem("ww-last-q") || "null"); } catch { last = null; }
  const onAsk = location.pathname === "/";
  if (!last || !last.q || (onAsk && !document.getElementById("empty"))) return;
  const css = document.createElement("style");
  css.textContent = `
#ww-back { position: fixed; left: 18px; bottom: 18px; z-index: 50; display: flex; align-items: center; gap: 10px; max-width: 320px;
  padding: 6px 12px 6px 7px; border-radius: 12px; text-decoration: none; color: #eceef2; font: 450 12.5px/1.3 Inter, system-ui, sans-serif;
  background: rgba(20, 20, 23, .72); border: 1px solid rgba(255, 255, 255, .14); box-shadow: 0 10px 30px rgba(0, 0, 0, .45);
  -webkit-backdrop-filter: blur(16px); backdrop-filter: blur(16px); transition: border-color .16s, transform .16s, background .16s; }
#ww-back:hover { border-color: rgba(255, 154, 77, .6); background: rgba(28, 22, 18, .85); transform: translateY(-2px); }
#ww-back .i { flex: none; width: 22px; height: 22px; border-radius: 7px; display: grid; place-items: center; color: #fff;
  background: linear-gradient(160deg, #f0792b, #8f2a0b); box-shadow: inset 0 1px 0 rgba(255, 255, 255, .22); font-size: 12px; }
#ww-back .t { display: grid; min-width: 0; }
#ww-back b { font-weight: 600; font-size: 12px; color: #ffb27a; }
#ww-back span.q { color: #b9bcc6; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-height: 0; opacity: 0; transition: max-height .18s, opacity .18s; }
#ww-back:hover span.q, #ww-back:focus-visible span.q { max-height: 18px; opacity: 1; }`;
  document.head.append(css);
  const a = document.createElement("a");
  a.id = "ww-back";
  a.href = "/?ask=" + encodeURIComponent(last.q) + (last.inv ? "&inv=" + encodeURIComponent(last.inv) : "");
  a.title = last.q;
  a.innerHTML = '<span class="i" aria-hidden="true">↩</span><span class="t"><b>Back to your question</b><span class="q"></span></span>';
  a.querySelector(".q").textContent = last.q;
  const put = () => document.body.append(a);
  if (document.body) put(); else addEventListener("DOMContentLoaded", put);
})();
