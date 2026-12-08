async function callApi(url, method, body) {
  const opts = { method };
  if (body) { opts.headers = { "Content-Type": "application/json" }; opts.body = JSON.stringify(body); }
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || ("HTTP " + r.status));
  return data;
}
function showResult(el, msg, ok) {
  // textContent, never innerHTML: messages can carry server error text,
  // and this must never become an HTML injection sink.
  const div = document.createElement("div");
  div.className = "alert alert-" + (ok ? "success" : "danger");
  div.textContent = msg;
  el.replaceChildren(div);
}
document.addEventListener("DOMContentLoaded", () => {
  const uploadForm = document.getElementById("upload-form");
  if (uploadForm) {
    let uploading = false;
    uploadForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (uploading) return;  // hard guard: extra clicks are ignored
      const out = document.getElementById("upload-result");
      const btn = uploadForm.querySelector("button[type=submit]");
      const fileInput = uploadForm.querySelector("input[type=file]");
      if (!fileInput.files || fileInput.files.length === 0) {
        showResult(out, "Please choose at least one invoice file first.", false);
        return;
      }
      uploading = true;
      const originalBtn = btn.innerHTML;
      // Build FormData BEFORE disabling anything: disabled controls are
      // excluded from FormData, which used to drop the files field -> 422.
      const formData = new FormData(uploadForm);
      const fileCount = fileInput.files.length;
      btn.disabled = true;
      fileInput.disabled = true;
      btn.innerHTML = "Uploading…";
      showResult(out, "Uploading " + fileCount + " file(s)…", true);
      try {
        const r = await fetch("/api/invoices/upload", { method: "POST", body: formData });
        const data = await r.json();
        if (!r.ok) {
          const d = data.detail;
          throw new Error(typeof d === "string" ? d
            : Array.isArray(d) ? d.map((x) => x.msg || JSON.stringify(x)).join("; ")
            : "upload failed (HTTP " + r.status + ")");
        }
        let msg = "Queued " + data.invoices.length + " invoice(s) — processing runs in the background, one at a time. Opening the Invoices page…";
        const rejected = data.errors || [];
        if (rejected.length) {
          msg = "Queued " + data.invoices.length + " invoice(s). Rejected: "
            + rejected.map((e) => e.filename + " (" + e.error + ")").join("; ")
            + ". Opening the Invoices page…";
        }
        showResult(out, msg, true);
        setTimeout(() => { window.location.href = "/invoices"; }, rejected.length ? 2500 : 900);
      } catch (err) {
        showResult(out, err.message, false);
        uploading = false;
        btn.disabled = false;
        fileInput.disabled = false;
        btn.innerHTML = originalBtn;
      }
    });
  }
  // Accounting panel: interactive inspector — click a row to see that
  // invoice's details + JSON; search filters the table; copy uses the
  // currently shown JSON.
  const recordsEl = document.getElementById("records-data");
  if (recordsEl) {
    const records = JSON.parse(recordsEl.textContent);
    const partners = JSON.parse(document.getElementById("partners-data").textContent);
    const partnerName = (code) => (partners.find((p) => p.partner_code === code) || {}).name || "";
    const pre = document.getElementById("raw-json");
    const yen = (n) => "¥" + Number(n).toLocaleString("en-US");
    let currentJsonText = pre.textContent;
    const highlight = (obj) => {
      let s = JSON.stringify(obj, null, 2)
        .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
      return s.replace(/("(\\u[a-f0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g,
        (m) => {
          let cls = "json-number";
          if (/^"/.test(m)) cls = /:$/.test(m) ? "json-key" : "json-string";
          else if (/true|false/.test(m)) cls = "json-bool";
          else if (/null/.test(m)) cls = "json-null";
          return '<span class="' + cls + '">' + m + "</span>";
        });
    };
    const showJson = (obj, title) => {
      currentJsonText = JSON.stringify(obj, null, 2);
      pre.innerHTML = highlight(obj);
      document.getElementById("json-title").textContent = title;
    };
    const selectRecord = (r) => {
      document.querySelectorAll(".acc-row").forEach((row) =>
        row.classList.toggle("acc-active", row.dataset.accId === r.accounting_id));
      document.getElementById("d-acc").textContent = r.accounting_id;
      document.getElementById("d-partner").textContent = partnerName(r.partner_code) + " (" + r.partner_code + ")";
      document.getElementById("d-number").textContent = r.invoice_number;
      document.getElementById("d-issue").textContent = r.issue_date;
      document.getElementById("d-due").textContent = r.due_date;
      document.getElementById("d-lines").textContent = r.line_count;
      document.getElementById("d-subtotal").textContent = yen(r.subtotal);
      document.getElementById("d-tax").textContent = yen(r.tax_amount);
      document.getElementById("d-total").textContent = yen(r.total_amount);
      const total = r.total_amount || 1;
      document.getElementById("d-bar-sub").style.width = (r.subtotal / total * 100) + "%";
      document.getElementById("d-bar-tax").style.width = (r.tax_amount / total * 100) + "%";
      showJson(r, "invoice " + r.accounting_id);
    };
    document.querySelectorAll(".acc-row").forEach((row) => {
      row.addEventListener("click", () => {
        const r = records.find((x) => x.accounting_id === row.dataset.accId);
        if (r) selectRecord(r);
      });
    });
    const search = document.getElementById("acc-search");
    if (search) search.addEventListener("input", () => {
      const q = search.value.trim().toLowerCase();
      document.querySelectorAll(".acc-row").forEach((row) => {
        row.style.display = row.textContent.toLowerCase().includes(q) ? "" : "none";
      });
    });
    if (records.length) selectRecord(records[0]);
    const copyBtn = document.getElementById("btn-copy-json");
    if (copyBtn) copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(currentJsonText);
        copyBtn.innerHTML = '<i class="bi bi-check-lg"></i> Copied';
        setTimeout(() => { copyBtn.innerHTML = '<i class="bi bi-clipboard"></i> Copy JSON'; }, 1500);
      } catch (e) { alert("Copy failed — select the JSON text manually."); }
    });
  }
  // Accounting panel: clear button (with confirm) resets both sides.
  const clearBtn = document.getElementById("btn-clear-accounting");
  if (clearBtn) {
    clearBtn.addEventListener("click", async () => {
      if (!confirm("Delete ALL registered invoices from the Accounting API? Local invoices will be marked NOT_REGISTERED again.")) return;
      clearBtn.disabled = true;
      try {
        await callApi("/api/accounting/clear", "POST");
        window.location.reload();
      } catch (err) {
        alert(err.message);
        clearBtn.disabled = false;
      }
    });
  }
  // Invoices list: while anything is queued/processing, refresh every 3s so
  // statuses move on their own — no manual reload, no re-clicking Upload.
  // Failed-reason: hover shows a tooltip, click opens the detail modal.
  if (window.bootstrap) {
    document.querySelectorAll("[data-bs-toggle='tooltip']")
      .forEach((el) => new bootstrap.Tooltip(el));
  }
  document.querySelectorAll(".fail-info-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("fail-modal-file").textContent = btn.dataset.filename;
      document.getElementById("fail-modal-reason").textContent = btn.dataset.reason;
      const ul = document.getElementById("fail-modal-details");
      ul.innerHTML = "";
      (btn.dataset.details || "").split("||").filter(Boolean).forEach((d) => {
        const li = document.createElement("li");
        li.textContent = d;
        ul.appendChild(li);
      });
      new bootstrap.Modal(document.getElementById("failModal")).show();
    });
  });
  if (window.location.pathname === "/invoices") {
    // Busyness keys on the EXTRACTION badge only: validation/review
    // badges also read PENDING (permanently, after a failed extraction),
    // and keying on any badge made this page reload every 3s forever.
    const busy = [...document.querySelectorAll(".js-extraction-badge")]
      .some((b) => b.textContent.trim() === "PENDING" || b.textContent.trim() === "PROCESSING");
    if (busy) setTimeout(() => window.location.reload(), 3000);
  }
  const form = document.getElementById("review-form");
  if (!form) return;
  const id = form.dataset.invoiceId;
  const out = document.getElementById("action-result");
  const collect = () => ({
    supplier_name: document.getElementById("f-supplier").value,
    partner_code: document.getElementById("f-partner").value || null,
    invoice_number: document.getElementById("f-number").value,
    issue_date: document.getElementById("f-issue").value,
    due_date: document.getElementById("f-due").value,
    lines: [...document.querySelectorAll("#lines-table tbody tr")].map((tr) => ({
      description: tr.querySelector(".l-desc").value,
      quantity: tr.querySelector(".l-qty").value === "" ? null : parseInt(tr.querySelector(".l-qty").value),
      unit: tr.querySelector(".l-unit").value || "式",
      unit_price: tr.querySelector(".l-price").value === "" ? null : parseInt(tr.querySelector(".l-price").value),
      amount: parseInt(tr.querySelector(".l-amount").value),
      tax_code: tr.querySelector(".l-tax").value
    }))
  });
  const wire = (btnId, fn, busyLabel, doneLabel) => {
    const b = document.getElementById(btnId);
    if (b) b.addEventListener("click", async () => {
      if (b.disabled) return;
      b.disabled = true;  // block double clicks while the call is in flight
      const original = b.innerHTML;
      const spinner = '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>';
      b.innerHTML = spinner + busyLabel;
      out.innerHTML = '<div class="alert alert-info d-flex align-items-center gap-2">'
        + spinner + "<span>" + busyLabel + " please wait.</span></div>";
      try {
        await fn();
        b.innerHTML = '<i class="bi bi-check-circle-fill me-1"></i>' + doneLabel;
        showResult(out, doneLabel + " — reloading…", true);
        setTimeout(() => location.reload(), 700);
      } catch (err) {
        showResult(out, err.message, false);
        b.innerHTML = original;
        b.disabled = false;
      }
    });
  };
  wire("btn-save", () => callApi("/api/invoices/" + id, "PUT", collect()),
       "Saving corrections…", "Saved");
  wire("btn-validate", () => callApi("/api/invoices/" + id + "/validate", "POST"),
       "Re-validating…", "Validated");
  wire("btn-approve", () => callApi("/api/invoices/" + id + "/approve", "POST"),
       "Approving…", "Approved");
  wire("btn-register", () => callApi("/api/invoices/" + id + "/register", "POST"),
       "Registering with Accounting API…", "Registered in Accounting API");
});
