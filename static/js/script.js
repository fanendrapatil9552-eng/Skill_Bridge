document.addEventListener("DOMContentLoaded", () => {
    const navToggle = document.querySelector(".nav-toggle");
    const navLinks = document.querySelector(".nav-links");

    if (navToggle && navLinks) {
        navToggle.addEventListener("click", () => {
            const isOpen = navLinks.classList.toggle("is-open");
            navToggle.setAttribute("aria-expanded", String(isOpen));
        });

        navLinks.querySelectorAll("a").forEach((link) => {
            link.addEventListener("click", () => {
                navLinks.classList.remove("is-open");
                navToggle.setAttribute("aria-expanded", "false");
            });
        });
    }

    document.querySelectorAll("[data-password-toggle]").forEach((toggle) => {
        const passwordInput = document.getElementById(
            toggle.getAttribute("aria-controls")
        );
        if (!passwordInput) return;

        toggle.addEventListener("click", () => {
            const isVisible = passwordInput.type === "password";
            passwordInput.type = isVisible ? "text" : "password";
            toggle.setAttribute("aria-pressed", String(isVisible));
            toggle.setAttribute(
                "aria-label",
                `${isVisible ? "Hide" : "Show"} password`
            );
            toggle.textContent = isVisible ? "Hide" : "Show";
        });
    });

    document.querySelectorAll(".flash-close").forEach((button) => {
        button.addEventListener("click", () => {
            button.closest(".flash-message")?.remove();
        });
    });

    const revealElements = document.querySelectorAll(".reveal");
    if ("IntersectionObserver" in window) {
        const revealObserver = new IntersectionObserver(
            (entries, observer) => {
                entries.forEach((entry) => {
                    if (entry.isIntersecting) {
                        entry.target.classList.add("is-visible");
                        observer.unobserve(entry.target);
                    }
                });
            },
            { threshold: 0.12 }
        );
        revealElements.forEach((element) => revealObserver.observe(element));
    } else {
        revealElements.forEach((element) => element.classList.add("is-visible"));
    }

    const scoreRing = document.querySelector("[data-score]");
    if (scoreRing) {
        const score = Number(scoreRing.dataset.score);
        if (Number.isFinite(score)) {
            scoreRing.style.setProperty(
                "--score",
                `${Math.min(100, Math.max(0, score))}%`
            );
        }
    }

    const chartBars = document.querySelectorAll("[data-chart-width]");
    if (chartBars.length) {
        const prefersReducedMotion = window.matchMedia(
            "(prefers-reduced-motion: reduce)"
        ).matches;
        chartBars.forEach((bar) => {
            const targetWidth = Number(bar.dataset.chartWidth);
            if (!Number.isFinite(targetWidth)) return;

            const width = `${Math.min(100, Math.max(0, targetWidth))}%`;
            if (prefersReducedMotion) {
                bar.style.width = width;
                return;
            }

            bar.style.width = "0%";
            requestAnimationFrame(() => {
                bar.style.width = width;
            });
        });
    }

    const fileInput = document.querySelector("#resume");
    const dropZone = document.querySelector(".drop-zone");
    const fileTitle = document.querySelector(".file-title");

    if (fileInput && dropZone && fileTitle) {
        fileInput.addEventListener("change", () => {
            const file = fileInput.files[0];
            if (!file) {
                fileTitle.textContent = "Drop your resume here or browse";
                return;
            }

            if (!file.name.toLowerCase().endsWith(".pdf")) {
                fileTitle.textContent = "Please choose a PDF file";
                fileInput.value = "";
                return;
            }

            const sizeInMb = file.size / (1024 * 1024);
            if (sizeInMb > 5) {
                fileTitle.textContent = "File exceeds the 5 MB limit";
                fileInput.value = "";
                return;
            }

            fileTitle.textContent = file.name;
        });

        ["dragenter", "dragover"].forEach((eventName) => {
            dropZone.addEventListener(eventName, (event) => {
                event.preventDefault();
                dropZone.classList.add("is-dragging");
            });
        });

        ["dragleave", "drop"].forEach((eventName) => {
            dropZone.addEventListener(eventName, (event) => {
                event.preventDefault();
                dropZone.classList.remove("is-dragging");
            });
        });

        dropZone.addEventListener("drop", (event) => {
            event.preventDefault();
            const file = event.dataTransfer?.files[0];
            if (!file) return;

            if (!file.name.toLowerCase().endsWith(".pdf")) {
                fileTitle.textContent = "Please choose a PDF file";
                return;
            }

            if (file.size > 5 * 1024 * 1024) {
                fileTitle.textContent = "File exceeds the 5 MB limit";
                return;
            }

            const transfer = new DataTransfer();
            transfer.items.add(file);
            fileInput.files = transfer.files;
            fileTitle.textContent = file.name;
        });
    }
});