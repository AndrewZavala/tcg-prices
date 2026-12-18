(function () {
  const form = document.getElementById("proxyForm");
  const listEl = document.getElementById("proxyList");
  const statusEl = document.getElementById("proxyStatus");
  const printBtn = document.getElementById("proxyPrint");
  const missesEl = document.getElementById("proxyMisses");
  const gridEl = document.getElementById("proxyGrid");
  let matched = [];

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function setStatus(text, isError) {
    statusEl.textContent = text;
    statusEl.classList.toggle("is-error", !!isError);
  }

  function render(data) {
    matched = (data.items || []).filter((row) => row.status === "matched" && row.image_url);
    const missed = (data.items || []).filter((row) => row.status !== "matched" || !row.image_url);
    const copies = matched.reduce((n, row) => n + row.quantity, 0);
    const pages = copies ? Math.ceil(copies / 9) : 0;
    setStatus(
      copies
        ? `${data.matched} matched, ${data.unmatched} not found. ${copies} card${copies === 1 ? "" : "s"} · ${pages} page${pages === 1 ? "" : "s"}.`
        : "No cards matched."
    );
    printBtn.hidden = copies === 0;
    missesEl.innerHTML = missed.length
      ? `<div class="sp-proxy-misses"><strong>Not printed</strong><ul>${missed
          .map((row) => `<li>${esc(row.raw)} <span class="sp-proxy-meta">(${esc(row.reason || "not found")})</span></li>`)
          .join("")}</ul></div>`
      : "";
    gridEl.innerHTML = matched
      .map(
        (row) => `<figure class="sp-proxy-card">
          <img src="${esc(row.image_url)}" alt="${esc(row.name)}" loading="lazy" />
          <figcaption>
            <strong>${row.quantity}× ${esc(row.name)}</strong><br />
            <span class="sp-proxy-meta">${esc(row.set_name)} #${esc(row.local_id)}</span>
          </figcaption>
        </figure>`
      )
      .join("");
  }

  function sheetHtml(copies) {
    const pages = [];
    for (let i = 0; i < copies.length; i += 9) {
      const cells = copies
        .slice(i, i + 9)
        .map(
          (card) =>
            `<div class="cell"><img src="${esc(card.image_url)}" alt="${esc(card.name)}" /></div>`
        )
        .join("");
      pages.push(`<section class="sheet">${cells}</section>`);
    }
    return pages.join("");
  }

  function openPrint() {
    const copies = [];
    for (const row of matched) {
      for (let i = 0; i < row.quantity; i++) copies.push(row);
    }
    if (!copies.length) return;
    const win = window.open("", "_blank");
    if (!win) {
      setStatus("Allow pop-ups to open the printable page.", true);
      return;
    }
    const pages = Math.ceil(copies.length / 9);
    win.document.open();
    win.document.write(`<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Proxies — ${copies.length} cards</title>
  <base href="${location.origin}/" />
  <style>
    @page { size: letter; margin: 0.31in 0.53in; }
    * { box-sizing: border-box; }
    body { margin: 0; background: #2b2b30; color: #111; font-family: Lato, sans-serif; }
    .toolbar {
      position: sticky; top: 0; z-index: 2;
      display: flex; gap: 12px; align-items: center;
      padding: 12px 16px; background: #16161a; color: #f3f3f6;
    }
    .toolbar button {
      font: inherit; font-weight: 700; color: #fff; cursor: pointer;
      background: #9b2c2c; border: 0; border-radius: 8px; padding: 0.45rem 0.8rem;
    }
    .toolbar p { margin: 0; font-size: 0.9rem; }
    .sheet {
      width: 7.44in; height: 10.38in; margin: 16px auto; background: #fff;
      display: grid; grid-template-columns: repeat(3, 2.48in); grid-template-rows: repeat(3, 3.46in);
      break-after: page; page-break-after: always;
    }
    .sheet:last-child { break-after: auto; page-break-after: auto; }
    .cell { width: 2.48in; height: 3.46in; overflow: hidden; }
    .cell img { display: block; width: 2.48in; height: 3.46in; object-fit: fill; }
    @media print {
      body { background: #fff; }
      .toolbar { display: none; }
      .sheet { margin: 0; }
    }
  </style>
</head>
<body>
  <div class="toolbar">
    <button type="button" onclick="window.print()">Print / Save as PDF</button>
    <p>${copies.length} cards · ${pages} page${pages === 1 ? "" : "s"} · 2.48″ × 3.46″ · Letter, 100% scale, default margins</p>
  </div>
  ${sheetHtml(copies)}
  <script>
    window.addEventListener("load", function () {
      var pending = Array.prototype.filter.call(document.images, function (img) { return !img.complete; });
      Promise.all(pending.map(function (img) {
        return new Promise(function (done) { img.onload = img.onerror = done; });
      })).then(function () { setTimeout(function () { window.print(); }, 250); });
    });
  </scr` + `ipt>
</body>
</html>`);
    win.document.close();
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = listEl.value;
    if (!text.trim()) {
      setStatus("Paste a list first.", true);
      return;
    }
    setStatus("Finding cards…");
    printBtn.hidden = true;
    try {
      const resp = await fetch("/api/proxies/match", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const detail = data.detail;
        throw new Error(typeof detail === "string" ? detail : "Couldn't match that list");
      }
      render(data);
    } catch (err) {
      setStatus(err.message || "Couldn't match that list", true);
    }
  });

  printBtn.addEventListener("click", openPrint);
})();
