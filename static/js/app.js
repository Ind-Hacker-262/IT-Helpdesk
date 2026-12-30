document.addEventListener("DOMContentLoaded", function () {
    const toggleBtn = document.getElementById("sidebarToggle");
    const sidebar = document.getElementById("appSidebar");
    if (toggleBtn && sidebar) {
        toggleBtn.addEventListener("click", function () {
            sidebar.classList.toggle("show-mobile");
        });
    }

    document.querySelectorAll("[data-confirm]").forEach(function (el) {
        el.addEventListener("click", function (event) {
            const msg = el.getAttribute("data-confirm");
            if (msg && !window.confirm(msg)) {
                event.preventDefault();
            }
        });
    });

    document.querySelectorAll("[data-password-toggle]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            const group = btn.closest(".input-group");
            const input = group ? group.querySelector("input") : null;
            if (!input) return;
            const show = input.type === "password";
            input.type = show ? "text" : "password";
            btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
            const eye = btn.querySelector(".icon-eye");
            const eyeOff = btn.querySelector(".icon-eye-off");
            if (eye && eyeOff) {
                eye.classList.toggle("d-none", show);
                eyeOff.classList.toggle("d-none", !show);
            }
        });
    });
});
