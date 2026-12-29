document.addEventListener("DOMContentLoaded", () => {
  // 1. Keep check-out at least one day after check-in on /bookings
  const checkInInput = document.querySelector(
    'form[action*="/bookings"] input[name="check_in"]'
  );
  const checkOutInput = document.querySelector(
    'form[action*="/bookings"] input[name="check_out"]'
  );

  if (checkInInput && checkOutInput) {
    const syncCheckoutMin = () => {
      if (!checkInInput.value) {
        checkOutInput.removeAttribute("min");
        return;
      }

      const start = new Date(`${checkInInput.value}T00:00:00`);
      if (Number.isNaN(start.getTime())) return;

      start.setDate(start.getDate() + 1);
      const minCheckout = start.toISOString().split("T")[0];
      checkOutInput.min = minCheckout;

      if (checkOutInput.value && checkOutInput.value < minCheckout) {
        checkOutInput.value = minCheckout;
      }
    };

    checkInInput.addEventListener("change", syncCheckoutMin);
    syncCheckoutMin();
  }

  // 2. Confirm actions using data-confirm (works regardless of Flask route slug)
  //    and guard against double submits only after confirmation passes.
  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const submitter = event.submitter;
      const confirmMessage =
        (submitter && submitter.dataset.confirm) || form.dataset.confirm;

      if (confirmMessage && !window.confirm(confirmMessage)) {
        event.preventDefault();
        return;
      }

      if (form.dataset.submitting === "true") {
        event.preventDefault();
        return;
      }

      form.dataset.submitting = "true";
      const buttonToDisable =
        submitter || form.querySelector('button[type="submit"], input[type="submit"]');

      if (buttonToDisable) {
        buttonToDisable.disabled = true;
        window.setTimeout(() => {
          buttonToDisable.disabled = false;
          form.dataset.submitting = "false";
        }, 4000);
      }
    });
  });

  // 3. Auto-hide non-error flash notices after 5 seconds
  document.querySelectorAll(".flash").forEach((flash) => {
    if (flash.classList.contains("error")) return;

    window.setTimeout(() => {
      flash.style.transition = "opacity 0.3s ease";
      flash.style.opacity = "0";
      window.setTimeout(() => flash.remove(), 350);
    }, 5000);
  });
});