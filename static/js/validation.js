/**
 * CaptureMoments - Client-side Form Validation
 */

document.addEventListener("DOMContentLoaded", () => {
  // Registration & Password Match Validation
  const registerForm = document.getElementById("registerForm");
  if (registerForm) {
    const pw = document.getElementById("regPassword");
    const confirmPw = document.getElementById("regConfirmPassword");
    const checkMatch = () => {
      if (!pw || !confirmPw) return;
      if (confirmPw.value && pw.value !== confirmPw.value) {
        confirmPw.setCustomValidity("Passwords do not match.");
      } else {
        confirmPw.setCustomValidity("");
      }
    };
    pw?.addEventListener("input", checkMatch);
    confirmPw?.addEventListener("input", checkMatch);
  }

  // Change Password Validation on Profile Page
  const changePwForm = document.getElementById("changePasswordForm");
  if (changePwForm) {
    const newPw = document.getElementById("newPassword");
    const confirmNew = document.getElementById("confirmNewPassword");
    const checkNewMatch = () => {
      if (!newPw || !confirmNew) return;
      if (confirmNew.value && newPw.value !== confirmNew.value) {
        confirmNew.setCustomValidity("New passwords do not match.");
      } else {
        confirmNew.setCustomValidity("");
      }
    };
    newPw?.addEventListener("input", checkNewMatch);
    confirmNew?.addEventListener("input", checkNewMatch);
  }

  // Generic Bootstrap validation styling
  document.querySelectorAll(".needs-validation").forEach((form) => {
    form.addEventListener(
      "submit",
      (event) => {
        if (!form.checkValidity()) {
          event.preventDefault();
          event.stopPropagation();
        }
        form.classList.add("was-validated");
      },
      false
    );
  });
});
