/* Wipetrail scanner: camera barcode scanning with an offline queue. */
(() => {
  "use strict";
  const root = document.querySelector("[data-scanner]");
  if (!root) return;

  const $ = (sel) => root.querySelector(sel);
  const els = {
    video: $("[data-video]"),
    viewfinder: $("[data-viewfinder]"),
    reticle: $("[data-reticle]"),
    laser: $("[data-laser]"),
    start: $("[data-start]"),
    engine: $("[data-engine]"),
    queue: $("[data-queue]"),
    batch: $("[data-batch]"),
    make: $("[data-make]"),
    model: $("[data-model]"),
    manual: $("[data-manual]"),
    manualInput: $("[data-manual-input]"),
    list: $("[data-list]"),
    empty: $("[data-empty]"),
    count: $("[data-count]"),
    countLabel: $("[data-count-label]"),
    batchLink: $("[data-batch-link]"),
    hint: $("[data-hint]"),
  };
  const QUEUE_KEY = "wipetrail.scanQueue";
  const FORMATS = ["code_128", "code_39", "code_93", "codabar", "ean_13", "ean_8", "upc_a", "upc_e", "itf", "qr_code", "data_matrix", "pdf417"];
  const DEBOUNCE_MS = 2500;
  let mode = new URLSearchParams(location.search).get("mode") === "lookup" ? "lookup" : "intake";
  let stream = null;
  let lastCode = "";
  let lastAt = 0;
  let audio = null;

  // ---- Feedback -----------------------------------------------------------
  function beep(ok) {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      const osc = audio.createOscillator();
      const gain = audio.createGain();
      osc.frequency.value = ok ? 1320 : 330;
      gain.gain.value = 0.08;
      osc.connect(gain).connect(audio.destination);
      osc.start();
      osc.stop(audio.currentTime + (ok ? 0.08 : 0.25));
    } catch (e) { /* audio is optional */ }
    if (navigator.vibrate) navigator.vibrate(ok ? 40 : [60, 40, 60]);
  }

  function flash() {
    els.viewfinder.classList.remove("flash");
    void els.viewfinder.offsetWidth;
    els.viewfinder.classList.add("flash");
  }

  function addRow(serial, label, status, href) {
    els.empty.hidden = true;
    const li = document.createElement("li");
    li.className = "new";
    const left = document.createElement(href ? "a" : "span");
    left.className = "serial";
    left.textContent = serial;
    if (href) left.href = href;
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.dataset.status = status;
    chip.textContent = label;
    li.append(left, chip);
    els.list.prepend(li);
    while (els.list.children.length > 50) els.list.lastChild.remove();
    return li;
  }

  // ---- Offline queue -------------------------------------------------------
  const readQueue = () => { try { return JSON.parse(localStorage.getItem(QUEUE_KEY)) || []; } catch (e) { return []; } };
  const writeQueue = (q) => { localStorage.setItem(QUEUE_KEY, JSON.stringify(q)); renderQueue(); };
  function renderQueue() {
    const n = readQueue().length;
    els.queue.hidden = n === 0;
    els.queue.textContent = `${n} scan${n === 1 ? "" : "s"} waiting to send`;
  }

  async function post(payload) {
    const response = await fetch(root.dataset.intakeUrl, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": root.dataset.csrf },
      body: JSON.stringify(payload),
    });
    let data = {};
    try { data = await response.json(); } catch (e) { /* not JSON */ }
    return { response, data };
  }

  async function flushQueue() {
    if (!navigator.onLine) return;
    const queue = readQueue();
    if (!queue.length) return;
    const remaining = [];
    for (const item of queue) {
      try {
        const { response, data } = await post(item);
        if (response.ok) {
          addRow(item.serial, data.result === "duplicate" ? "Already in batch" : "Added (synced)", data.result === "duplicate" ? "aborted" : "passed", data.device && data.device.url);
        } else if (response.status >= 500) {
          remaining.push(item);
        } else {
          addRow(item.serial, data.error || "Rejected", "failed");
        }
      } catch (e) {
        remaining.push(item);
      }
    }
    writeQueue(remaining);
    refreshBatch();
  }

  // ---- Batch state --------------------------------------------------------
  async function refreshBatch() {
    const ref = els.batch.value;
    els.batchLink.hidden = !ref;
    if (!ref) { els.count.textContent = "0"; return; }
    els.batchLink.href = `/batches/${encodeURIComponent(ref)}/`;
    try {
      const res = await fetch(root.dataset.batchUrl.replace("__REF__", encodeURIComponent(ref)), { credentials: "same-origin" });
      if (!res.ok) return;
      const data = await res.json();
      els.count.textContent = data.count;
      els.countLabel.textContent = data.expected ? `of ${data.expected} expected in ${data.batch}` : `scanned into ${data.batch}`;
    } catch (e) { /* offline */ }
  }

  // ---- Handling a code ------------------------------------------------------
  function normalize(code) {
    return String(code || "").replace(/\s+/g, "").toUpperCase();
  }

  async function handle(raw) {
    const serial = normalize(raw);
    if (!serial) return;
    const now = Date.now();
    if (serial === lastCode && now - lastAt < DEBOUNCE_MS) return;
    lastCode = serial;
    lastAt = now;
    flash();
    if (mode === "lookup") return lookup(serial);
    const batch = els.batch.value;
    if (!batch) {
      beep(false);
      addRow(serial, "Choose a batch first", "failed");
      return;
    }
    const payload = { batch, serial, make: els.make.value.trim(), model: els.model.value.trim() };
    if (!navigator.onLine) {
      writeQueue([...readQueue(), payload]);
      beep(true);
      addRow(serial, "Saved offline", "aborted");
      return;
    }
    try {
      const { response, data } = await post(payload);
      if (response.ok) {
        const dup = data.result === "duplicate";
        beep(!dup);
        addRow(serial, dup ? "Already in batch" : data.warning ? `Added · ${data.warning}` : "Added", dup ? "aborted" : "passed", data.device && data.device.url);
        els.count.textContent = data.batch_count;
      } else if (response.status === 403) {
        beep(false);
        addRow(serial, "Signed out: reload the page", "failed");
      } else {
        beep(false);
        addRow(serial, data.error || `Error ${response.status}`, "failed");
      }
    } catch (e) {
      writeQueue([...readQueue(), payload]);
      beep(true);
      addRow(serial, "Saved offline", "aborted");
    }
  }

  async function lookup(serial) {
    try {
      const res = await fetch(`${root.dataset.lookupUrl}?serial=${encodeURIComponent(serial)}`, { credentials: "same-origin" });
      const data = await res.json();
      if (data.devices.length === 1) {
        beep(true);
        location.href = data.devices[0].url;
      } else if (data.devices.length > 1) {
        beep(true);
        data.devices.forEach((d) => addRow(`${d.serial} · ${d.batch}`, d.status_label, d.status, d.url));
      } else {
        beep(false);
        addRow(serial, "Not found", "failed");
      }
    } catch (e) {
      beep(false);
      addRow(serial, "Offline: try again", "failed");
    }
  }

  // ---- Camera ----------------------------------------------------------------
  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src;
      s.onload = resolve;
      s.onerror = reject;
      document.head.append(s);
    });
  }

  async function nativeDetector() {
    if (!("BarcodeDetector" in window)) return null;
    try {
      const supported = await window.BarcodeDetector.getSupportedFormats();
      const formats = FORMATS.filter((f) => supported.includes(f));
      return formats.length ? new window.BarcodeDetector({ formats }) : null;
    } catch (e) {
      return null;
    }
  }

  async function startCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      els.engine.textContent = "This browser cannot use the camera here (it needs HTTPS). Type serials or use a USB scanner.";
      return;
    }
    els.start.disabled = true;
    els.engine.textContent = "Starting camera…";
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
    } catch (e) {
      els.start.disabled = false;
      els.engine.textContent = `Camera unavailable: ${e.message || e.name}. Type serials or use a USB scanner.`;
      return;
    }
    els.video.srcObject = stream;
    els.video.hidden = false;
    els.reticle.hidden = false;
    els.laser.hidden = false;
    els.start.hidden = true;
    await els.video.play();

    const detector = await nativeDetector();
    if (detector) {
      els.engine.textContent = "Scanning · built-in barcode detector";
      const tick = async () => {
        if (!stream) return;
        try {
          const codes = await detector.detect(els.video);
          if (codes.length) handle(codes[0].rawValue);
        } catch (e) { /* frame not ready */ }
        setTimeout(tick, 120);
      };
      tick();
      return;
    }
    try {
      await loadScript(root.dataset.zxing);
      const reader = new window.ZXing.BrowserMultiFormatReader();
      els.engine.textContent = "Scanning · ZXing";
      reader.decodeFromStream(stream, els.video, (result) => { if (result) handle(result.getText()); });
    } catch (e) {
      els.engine.textContent = "Could not load the barcode reader. Type serials or use a USB scanner.";
    }
  }

  // ---- Wiring -------------------------------------------------------------------
  function setMode(next) {
    mode = next;
    root.querySelectorAll("[data-mode]").forEach((a) => a.classList.toggle("active", a.dataset.mode === mode));
    root.querySelectorAll("[data-intake-only]").forEach((el) => { el.hidden = mode !== "intake"; });
    els.hint.textContent = mode === "intake"
      ? "Point the camera at the serial number barcode."
      : "Scan a serial to open the device's custody record.";
    els.countLabel.parentElement.parentElement.hidden = mode !== "intake";
  }

  root.querySelectorAll("[data-mode]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    setMode(a.dataset.mode);
    history.replaceState(null, "", `?mode=${a.dataset.mode}${els.batch.value ? `&batch=${encodeURIComponent(els.batch.value)}` : ""}`);
  }));
  els.start.addEventListener("click", startCamera);
  els.manual.addEventListener("submit", (e) => {
    e.preventDefault();
    const value = els.manualInput.value;
    els.manualInput.value = "";
    lastCode = "";
    handle(value);
    els.manualInput.focus();
  });
  els.batch.addEventListener("change", () => {
    localStorage.setItem("wipetrail.batch", els.batch.value);
    refreshBatch();
  });
  window.addEventListener("online", flushQueue);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && stream) {
      stream.getTracks().forEach((t) => t.stop());
      stream = null;
      els.video.hidden = true;
      els.reticle.hidden = true;
      els.laser.hidden = true;
      els.start.hidden = false;
      els.start.disabled = false;
      els.engine.textContent = "Camera paused";
    }
  });

  if (!els.batch.value) {
    const remembered = localStorage.getItem("wipetrail.batch");
    if (remembered && [...els.batch.options].some((o) => o.value === remembered)) els.batch.value = remembered;
  }
  setMode(mode);
  renderQueue();
  refreshBatch();
  flushQueue();
})();
