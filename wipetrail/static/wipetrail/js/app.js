/* Wipetrail: small progressive enhancements. Everything works without them. */
(() => {
  "use strict";

  // Offline support for the scanner.
  const sw = document.body && document.body.dataset.sw;
  if (sw && "serviceWorker" in navigator) {
    window.addEventListener("load", () => navigator.serviceWorker.register(sw, { scope: "/" }).catch(() => {}));
  }

  // Confirm destructive buttons.
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-confirm]");
    if (button && !window.confirm(button.dataset.confirm)) event.preventDefault();
  });

  // Click a token to copy it.
  document.querySelectorAll("[data-copy]").forEach((el) => {
    el.title = "Click to copy";
    el.style.cursor = "copy";
    el.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(el.textContent.trim());
        el.dataset.copied = "1";
        const original = el.textContent;
        el.textContent = "Copied ✓";
        setTimeout(() => { el.textContent = original; }, 1200);
      } catch (e) { /* clipboard unavailable */ }
    });
  });

  // Handoff: "use my location" finds the nearest known town.
  const handoff = document.querySelector("[data-handoff]");
  if (handoff) {
    const button = handoff.querySelector("[data-locate]");
    const status = handoff.querySelector("[data-locate-status]");
    const town = handoff.querySelector("#id_town");
    const lat = handoff.querySelector("#id_latitude");
    const lon = handoff.querySelector("#id_longitude");
    const details = handoff.querySelector("[data-new-town]");
    if (!("geolocation" in navigator)) button.hidden = true;
    button.addEventListener("click", () => {
      status.textContent = "Finding your location…";
      navigator.geolocation.getCurrentPosition(async (pos) => {
        const la = pos.coords.latitude.toFixed(4);
        const lo = pos.coords.longitude.toFixed(4);
        lat.value = la;
        lon.value = lo;
        try {
          const res = await fetch(`/api/v1/towns/nearest?lat=${la}&lon=${lo}`, { credentials: "same-origin" });
          const data = await res.json();
          if (data.town) {
            town.value = data.town.label;
            status.textContent = `Nearest known town: ${data.town.label} (${data.distance_km} km away).`;
          } else {
            details.open = true;
            status.textContent = "No known town nearby. Type the town's name; its coordinates are filled in.";
            town.focus();
          }
        } catch (e) {
          details.open = true;
          status.textContent = "Location found. Type the town's name.";
        }
      }, (err) => {
        status.textContent = `Location unavailable: ${err.message}`;
      }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 600000 });
    });
  }
})();
