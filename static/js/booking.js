/**
 * CaptureMoments - Interactive Booking Price & Live Availability Checker
 */

document.addEventListener("DOMContentLoaded", () => {
  const photographerSelect = document.getElementById("photographerSelect");
  const dateInput = document.getElementById("eventDate");
  const timeSlotSelect = document.getElementById("timeSlotSelect");
  const packageContainer = document.getElementById("packageOptionsContainer");
  const summaryPhotographer = document.getElementById("summaryPhotographer");
  const summaryDate = document.getElementById("summaryDate");
  const summarySlot = document.getElementById("summarySlot");
  const summaryPackage = document.getElementById("summaryPackage");
  const summaryPrice = document.getElementById("summaryPrice");
  const summaryDueNow = document.getElementById("summaryDueNow");
  const summaryBalance = document.getElementById("summaryBalance");
  const summaryPayPercent = document.getElementById("summaryPayPercent");
  const summaryPaymentMethod = document.getElementById("summaryPaymentMethod");
  const paymentMethodSelect = document.getElementById("paymentMethodSelect");
  const slotStatusHint = document.getElementById("slotAvailabilityHint");

  if (!photographerSelect || !dateInput || !timeSlotSelect) return;

  const formatInr = (val) => Number(val || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 });

  const updateSummary = () => {
    const selectedOpt = photographerSelect.options[photographerSelect.selectedIndex];
    if (summaryPhotographer && selectedOpt) {
      summaryPhotographer.textContent = selectedOpt.textContent.split("—")[0].trim();
    }
    if (summaryDate) {
      summaryDate.textContent = dateInput.value || "Select date";
    }
    if (summarySlot) {
      summarySlot.textContent = timeSlotSelect.value || "Select time";
    }
    if (summaryPaymentMethod && paymentMethodSelect) {
      summaryPaymentMethod.textContent = paymentMethodSelect.value;
    }

    const checkedPkg = document.querySelector('input[name="package_name"]:checked');
    if (checkedPkg && summaryPackage && summaryPrice) {
      summaryPackage.textContent = checkedPkg.value;
      const price = parseFloat(checkedPkg.getAttribute("data-price") || "0");
      summaryPrice.textContent = `₹${formatInr(price)}`;

      const plan = document.querySelector('input[name="payment_plan"]:checked')?.value || "advance_30";
      const dueNow = plan === "advance_30" ? Math.round(price * 0.3) : Math.round(price);
      const balance = Math.max(0, Math.round(price - dueNow));
      if (summaryPayPercent) summaryPayPercent.textContent = plan === "advance_30" ? "30%" : "100%";
      if (summaryDueNow) summaryDueNow.textContent = `₹${formatInr(dueNow)}`;
      if (summaryBalance) summaryBalance.textContent = `₹${formatInr(balance)}`;
    }
  };

  const renderPackages = (packages, preselectedName = "") => {
    if (!packageContainer || !Array.isArray(packages)) return;
    packageContainer.innerHTML = "";
    packages.forEach((pkg, idx) => {
      const isChecked = preselectedName
        ? pkg.name === preselectedName
        : idx === 0;
      const col = document.createElement("div");
      col.className = "col-md-4";
      col.innerHTML = `
        <label class="package-card d-block h-100 cursor-pointer ${isChecked ? "selected" : ""}">
          <div class="d-flex justify-content-between align-items-start mb-2">
            <div class="form-check">
              <input class="form-check-input" type="radio" name="package_name"
                     value="${pkg.name}" data-price="${pkg.price}" ${isChecked ? "checked" : ""} required>
              <span class="fw-bold ms-1">${pkg.name}</span>
            </div>
            <span class="fw-bold text-dark">₹${formatInr(pkg.price)}</span>
          </div>
          <div class="small text-muted mb-1"><i class="bi bi-clock me-1"></i>${pkg.duration_hours} Hours</div>
          <div class="small fw-medium text-secondary mb-1">${pkg.deliverables}</div>
          <div class="small text-muted">${pkg.description}</div>
        </label>
      `;
      packageContainer.appendChild(col);
    });

    packageContainer.querySelectorAll('input[name="package_name"]').forEach((radio) => {
      radio.addEventListener("change", () => {
        packageContainer.querySelectorAll(".package-card").forEach((c) => c.classList.remove("selected"));
        radio.closest(".package-card")?.classList.add("selected");
        updateSummary();
      });
    });
    updateSummary();
  };

  const refreshAvailability = async (keepSelectedPackage = true) => {
    const pid = photographerSelect.value;
    const dateVal = dateInput.value;
    if (!pid) return;

    const currentPkg = keepSelectedPackage
      ? document.querySelector('input[name="package_name"]:checked')?.value || ""
      : "";

    try {
      const url = `/api/availability/${encodeURIComponent(pid)}${dateVal ? `?date=${encodeURIComponent(dateVal)}` : ""}`;
      const res = await fetch(url);
      if (!res.ok) return;
      const data = await res.json();

      if (data.packages) {
        renderPackages(data.packages, currentPkg);
      }

      if (Array.isArray(data.slots)) {
        const previousSlot = timeSlotSelect.value;
        Array.from(timeSlotSelect.options).forEach((opt) => {
          const match = data.slots.find((s) => s.time_slot === opt.value);
          if (match) {
            opt.disabled = !match.is_available;
            opt.textContent = match.is_available
              ? `${match.time_slot} (Available)`
              : `${match.time_slot} (${match.reason})`;
          }
        });

        // Auto-select first available slot if current selection became unavailable
        const selectedOption = timeSlotSelect.options[timeSlotSelect.selectedIndex];
        if (selectedOption && selectedOption.disabled) {
          const firstValid = Array.from(timeSlotSelect.options).find((o) => !o.disabled);
          if (firstValid) timeSlotSelect.value = firstValid.value;
        } else if (previousSlot) {
          timeSlotSelect.value = previousSlot;
        }

        const anyAvailable = data.slots.some((s) => s.is_available);
        if (slotStatusHint) {
          slotStatusHint.className = anyAvailable ? "small text-success mt-1" : "small text-danger mt-1";
          slotStatusHint.textContent = anyAvailable
            ? "Live check: available slots shown for the selected date."
            : "All time slots on this date are currently booked or blocked. Please pick another date.";
        }
      }
      updateSummary();
    } catch (err) {
      console.warn("Availability check skipped:", err);
    }
  };

  photographerSelect.addEventListener("change", () => refreshAvailability(false));
  dateInput.addEventListener("change", () => refreshAvailability(true));
  timeSlotSelect.addEventListener("change", updateSummary);
  paymentMethodSelect?.addEventListener("change", updateSummary);
  document.querySelectorAll('input[name="payment_plan"]').forEach((radio) => {
    radio.addEventListener("change", updateSummary);
  });

  // Attach listeners to initial server-rendered package cards
  document.querySelectorAll('input[name="package_name"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      document.querySelectorAll(".package-card").forEach((c) => c.classList.remove("selected"));
      radio.closest(".package-card")?.classList.add("selected");
      updateSummary();
    });
  });

  refreshAvailability(true);
  updateSummary();
});
