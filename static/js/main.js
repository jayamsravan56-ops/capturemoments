/**
 * CaptureMoments - Core UI Interactions
 */

document.addEventListener("DOMContentLoaded", () => {
  // Password visibility toggle buttons
  document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-toggle-password");
      const input = document.getElementById(targetId);
      if (!input) return;
      const isHidden = input.type === "password";
      input.type = isHidden ? "text" : "password";
      const icon = btn.querySelector("i");
      if (icon) {
        icon.classList.toggle("bi-eye", !isHidden);
        icon.classList.toggle("bi-eye-slash", isHidden);
      }
      btn.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
    });
  });

  // Demo quick-fill & optional 1-click auto-login buttons on login pages
  document.querySelectorAll("[data-demo-email]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const emailField = document.getElementById("loginEmail");
      const passField = document.getElementById("loginPassword");
      if (emailField && passField) {
        emailField.value = btn.getAttribute("data-demo-email");
        passField.value = btn.getAttribute("data-demo-password");
        if (btn.getAttribute("data-demo-submit") === "true") {
          emailField.closest("form")?.submit();
        }
      }
    });
  });

  // Portfolio image lightbox / switcher on photographer details
  const mainPreview = document.getElementById("portfolioMainPreview");
  document.querySelectorAll("[data-portfolio-thumb]").forEach((thumb) => {
    thumb.addEventListener("click", () => {
      if (mainPreview) {
        mainPreview.src = thumb.getAttribute("data-portfolio-thumb");
      }
    });
  });
});
