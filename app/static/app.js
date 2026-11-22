"use strict";

// Dashboard bars: height comes from data attributes so the CSP can stay strict.
document.querySelectorAll(".chart").forEach((chart) => {
  const max = Number(chart.dataset.max || 0);
  chart.querySelectorAll(".chart-bar").forEach((bar) => {
    const value = Number(bar.dataset.value || 0);
    const pct = max > 0 ? Math.max(4, Math.round((value / max) * 100)) : 4;
    bar.style.height = `${pct}%`;
  });
});

const uploader = document.querySelector(".uploader");
if (uploader) {
  const input = uploader.querySelector("#attachment-input");
  const statusEl = uploader.querySelector("#upload-status");
  const ticketId = uploader.dataset.ticketId;
  const maxBytes = Number(uploader.dataset.maxBytes || 0);
  const allowed = (uploader.dataset.allowed || "").split(",").filter(Boolean);
  const pollProcessing = uploader.dataset.pollProcessing === "1";

  const say = (message, kind) => {
    statusEl.textContent = message;
    statusEl.className = `upload-status${kind ? " " + kind : ""}`;
  };

  const extensionOf = (name) => {
    const idx = name.lastIndexOf(".");
    return idx === -1 ? "" : name.slice(idx).toLowerCase();
  };

  const presign = async (file) => {
    const response = await fetch(`/api/tickets/${ticketId}/attachments/presign`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: file.name, size: file.size, content_type: file.type || "application/octet-stream" }),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Presign failed (${response.status})`);
    }
    return response.json();
  };

  const poll = async (attachmentId) => {
    for (let attempt = 0; attempt < 8; attempt += 1) {
      const response = await fetch(`/api/attachments/${attachmentId}/status`, { cache: "no-store" });
      if (response.ok) {
        const body = await response.json();
        if (body.status === "processed" || body.status === "rejected") return body.status;
      }
      await new Promise((resolve) => setTimeout(resolve, 1200));
    }
    return "uploaded";
  };

  input.addEventListener("change", async () => {
    const file = input.files[0];
    if (!file) return;
    if (!allowed.includes(extensionOf(file.name))) {
      say(`That file type is not allowed (${allowed.join(", ")}).`, "error");
      input.value = "";
      return;
    }
    if (maxBytes && file.size > maxBytes) {
      say(`File is larger than ${Math.round(maxBytes / (1024 * 1024))} MB.`, "error");
      input.value = "";
      return;
    }

    try {
      say(`Requesting upload slot for ${file.name}...`);
      const ticket = await presign(file);

      say("Uploading to storage...");
      const put = await fetch(ticket.upload_url, {
        method: ticket.method || "PUT",
        headers: ticket.headers || { "Content-Type": file.type },
        body: file,
      });
      if (!put.ok) throw new Error(`Upload failed (${put.status})`);

      say("Confirming upload...");
      const complete = await fetch(`/api/attachments/${ticket.attachment_id}/complete`, { method: "POST" });
      if (!complete.ok) {
        const body = await complete.json().catch(() => ({}));
        throw new Error(body.detail || `Confirmation failed (${complete.status})`);
      }

      say("Waiting for the file-processing Lambda...");
      const finalStatus = pollProcessing ? await poll(ticket.attachment_id) : "uploaded";
      say(
        finalStatus === "rejected"
          ? "Rejected by the file scanner."
          : finalStatus === "processed"
            ? "Uploaded and validated."
            : "Uploaded. Validation is still running.",
        finalStatus === "rejected" ? "error" : "ok",
      );
      setTimeout(() => window.location.reload(), 900);
    } catch (error) {
      say(error.message || "Upload failed.", "error");
      input.value = "";
    }
  });
}
