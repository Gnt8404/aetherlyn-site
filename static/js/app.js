(() => {
    "use strict";

    /* Контент виден без JS: класс js включает reveal-анимации только после загрузки скрипта. */
    document.documentElement.classList.remove("no-js");
    document.documentElement.classList.add("js");

    const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    const isReduced = () => motionQuery.matches;
    const isMobile = () => window.matchMedia("(max-width: 600px)").matches;

    const header = document.getElementById("site-header");
    const navToggle = document.getElementById("nav-toggle");
    const mainNav = document.getElementById("main-nav");
    const progress = document.getElementById("scroll-progress");
    const parallaxNodes = Array.from(document.querySelectorAll("[data-parallax]"));

    /* Шапка, прогресс скролла и параллакс — один passive-слушатель и один кадр. */
    let scrollTicking = false;
    const updateScroll = () => {
        const y = window.scrollY || 0;
        if (header) header.classList.toggle("is-scrolled", y > 20);
        if (progress) {
            const max = document.documentElement.scrollHeight - window.innerHeight;
            const value = max > 0 ? Math.min(1, Math.max(0, y / max)) : 0;
            progress.style.setProperty("--progress", value.toFixed(4));
        }
        const offset = Math.min(y, window.innerHeight);
        for (const node of parallaxNodes) {
            const speed = parseFloat(node.getAttribute("data-parallax")) || 0;
            node.style.setProperty("--parallax-y", isReduced() ? "0px" : `${(offset * speed).toFixed(1)}px`);
        }
        scrollTicking = false;
    };
    const requestScrollUpdate = () => {
        if (scrollTicking) return;
        scrollTicking = true;
        window.requestAnimationFrame(updateScroll);
    };
    updateScroll();
    window.addEventListener("scroll", requestScrollUpdate, { passive: true });
    window.addEventListener("resize", requestScrollUpdate, { passive: true });

    /* Мобильное меню. */
    if (navToggle && mainNav) {
        const setNav = (open) => {
            mainNav.classList.toggle("is-open", open);
            navToggle.classList.toggle("is-open", open);
            navToggle.setAttribute("aria-expanded", String(open));
            navToggle.setAttribute("aria-label", open ? "Закрыть меню" : "Открыть меню");
        };
        navToggle.addEventListener("click", (event) => {
            event.stopPropagation();
            setNav(!mainNav.classList.contains("is-open"));
        });
        mainNav.querySelectorAll("a").forEach((link) => {
            link.addEventListener("click", () => setNav(false));
        });
        document.addEventListener("click", (event) => {
            if (!mainNav.classList.contains("is-open")) return;
            if (mainNav.contains(event.target) || navToggle.contains(event.target)) return;
            setNav(false);
        });
        document.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && mainNav.classList.contains("is-open")) {
                setNav(false);
                navToggle.focus();
            }
        });
    }

    /* Всплывающее уведомление для копирования. */
    const toast = (message) => {
        let node = document.querySelector(".toast");
        if (!node) {
            node = document.createElement("div");
            node.className = "toast";
            node.setAttribute("role", "status");
            node.setAttribute("aria-live", "polite");
            document.body.appendChild(node);
        }
        node.textContent = message;
        node.classList.add("is-visible");
        window.clearTimeout(node._timer);
        node._timer = window.setTimeout(() => node.classList.remove("is-visible"), 2200);
    };

    const copyText = async (text) => {
        try {
            if (navigator.clipboard && window.isSecureContext) {
                await navigator.clipboard.writeText(text);
                return true;
            }
        } catch (_) {
            /* fallback ниже */
        }
        const field = document.createElement("textarea");
        field.value = text;
        field.setAttribute("readonly", "");
        field.style.position = "fixed";
        field.style.opacity = "0";
        document.body.appendChild(field);
        field.select();
        let ok = false;
        try {
            ok = document.execCommand("copy");
        } catch (_) {
            ok = false;
        }
        field.remove();
        return ok;
    };

    document.querySelectorAll("[data-copy]").forEach((element) => {
        element.addEventListener("click", async () => {
            const value = element.getAttribute("data-copy") || "";
            if (!value) return;
            const ok = await copyText(value);
            toast(ok ? `Скопировано: ${value}` : "Не удалось скопировать");
            element.classList.add("is-copied");
            window.setTimeout(() => element.classList.remove("is-copied"), 900);
        });
    });

    /* Обратный отсчёт до вайпа — пересчёт раз в минуту. */
    const countdownRoot = document.querySelector("[data-wipe]");
    if (countdownRoot) {
        const target = new Date(countdownRoot.getAttribute("data-wipe"));
        if (!Number.isNaN(target.getTime())) {
            const days = countdownRoot.querySelector("[data-countdown-days]");
            const hours = countdownRoot.querySelector("[data-countdown-hours]");
            const minutes = countdownRoot.querySelector("[data-countdown-minutes]");
            const pad = (number) => String(Math.max(0, number)).padStart(2, "0");
            const tick = () => {
                const delta = Math.max(0, target.getTime() - Date.now());
                const totalMinutes = Math.floor(delta / 60000);
                if (days) days.textContent = pad(Math.floor(totalMinutes / 1440));
                if (hours) hours.textContent = pad(Math.floor(totalMinutes / 60) % 24);
                if (minutes) minutes.textContent = pad(totalMinutes % 60);
            };
            tick();
            window.setInterval(tick, 60000);
        }
    }

    /* Scroll-reveal с задержкой по индексу внутри группы. */
    const revealNodes = Array.from(document.querySelectorAll(".reveal"));
    if (revealNodes.length) {
        if (isReduced() || !("IntersectionObserver" in window)) {
            revealNodes.forEach((node) => node.classList.add("is-visible"));
        } else {
            const groupCounters = new WeakMap();
            revealNodes.forEach((node) => {
                const parent = node.parentElement;
                const index = parent ? (groupCounters.get(parent) || 0) : 0;
                if (parent) groupCounters.set(parent, index + 1);
                node.dataset.revealIndex = String(index);
            });
            const revealObserver = new IntersectionObserver((entries, observer) => {
                for (const entry of entries) {
                    if (!entry.isIntersecting) continue;
                    const node = entry.target;
                    const index = Math.min(parseInt(node.dataset.revealIndex || "0", 10) || 0, 6);
                    const delay = index * (isMobile() ? 35 : 70);
                    node.style.transitionDelay = `${delay}ms`;
                    node.classList.add("is-visible");
                    observer.unobserve(node);
                    /* После появления возвращаем карточкам их hover-переходы. */
                    window.setTimeout(() => {
                        node.style.transitionDelay = "";
                        node.classList.remove("reveal", "is-visible");
                    }, 820 + delay);
                }
            }, { threshold: 0.1, rootMargin: "0px 0px -8% 0px" });
            revealNodes.forEach((node) => revealObserver.observe(node));
        }
    }

    /* Анимированные числа: от 0 до значения при первом появлении. */
    const counters = Array.from(document.querySelectorAll("[data-countup]"));
    if (counters.length) {
        const formatNumber = (value, decimals) => {
            if (decimals > 0) return value.toFixed(decimals);
            return new Intl.NumberFormat("ru-RU").format(Math.round(value)).replace(/\u00A0/g, " ");
        };
        let counterBudget = isMobile() ? 45 : 90;
        const animateCounter = (node) => {
            if (node.dataset.counted === "1") return;
            node.dataset.counted = "1";
            const raw = parseFloat(node.getAttribute("data-countup") || "0");
            const decimals = parseInt(node.getAttribute("data-decimals") || "0", 10) || 0;
            const suffix = node.getAttribute("data-suffix") || "";
            if (!Number.isFinite(raw)) return;
            const finalText = formatNumber(raw, decimals) + suffix;
            if (isReduced() || counterBudget <= 0 || document.hidden) {
                node.textContent = finalText;
                return;
            }
            counterBudget -= 1;
            const duration = isMobile() ? 650 : 950;
            const start = performance.now();
            node.textContent = formatNumber(0, decimals) + suffix;
            const step = (now) => {
                const progressValue = Math.min(1, (now - start) / duration);
                const eased = 1 - Math.pow(1 - progressValue, 3);
                node.textContent = progressValue < 1
                    ? formatNumber(raw * eased, decimals) + suffix
                    : finalText;
                if (progressValue < 1) window.requestAnimationFrame(step);
            };
            window.requestAnimationFrame(step);
        };
        if (isReduced() || !("IntersectionObserver" in window)) {
            counters.forEach(animateCounter);
        } else {
            const counterObserver = new IntersectionObserver((entries, observer) => {
                for (const entry of entries) {
                    if (!entry.isIntersecting) continue;
                    observer.unobserve(entry.target);
                    animateCounter(entry.target);
                }
            }, { threshold: 0.35 });
            counters.forEach((node) => counterObserver.observe(node));
        }
    }

    /* Скины: fallback при недоступности внешнего сервиса. */
    const AVATAR_FALLBACK = "/static/img/avatar-fallback.svg";
    const applyAvatarFallback = (image) => {
        if (image.dataset.fallbackApplied === "1") return;
        image.dataset.fallbackApplied = "1";
        image.src = AVATAR_FALLBACK;
    };
    document.querySelectorAll('img[src*="mc-heads.net"]').forEach((image) => {
        image.addEventListener("error", () => applyAvatarFallback(image), { once: true });
        if (image.complete && image.naturalWidth === 0) applyAvatarFallback(image);
    });

    /* Flash-сообщения исчезают сами. */
    document.querySelectorAll(".flash").forEach((flash) => {
        window.setTimeout(() => {
            flash.classList.add("is-leaving");
            window.setTimeout(() => flash.remove(), 400);
        }, 6000);
    });

    /* Фоновые угольки: один canvas, пауза в скрытой вкладке, меньше частиц на мобилке. */
    const canvas = document.getElementById("embers");
    if (!canvas || isReduced()) return;
    const context = canvas.getContext("2d", { alpha: true });
    if (!context) return;

    let width = 0;
    let height = 0;
    let particles = [];
    let last = performance.now();
    let running = true;
    const palette = ["223,193,138", "102,239,210", "172,144,255"];

    const resize = () => {
        const ratio = Math.min(window.devicePixelRatio || 1, 2);
        width = window.innerWidth;
        height = window.innerHeight;
        canvas.width = Math.floor(width * ratio);
        canvas.height = Math.floor(height * ratio);
        context.setTransform(ratio, 0, 0, ratio, 0, 0);
        const mobile = window.matchMedia("(max-width: 600px)").matches;
        const count = mobile ? 16 : Math.min(60, Math.max(24, Math.floor(width / 30)));
        particles = Array.from({ length: count }, () => ({
            x: Math.random() * width,
            y: Math.random() * height,
            radius: Math.random() * 1.5 + 0.4,
            speedX: (Math.random() - 0.5) * 0.12,
            speedY: -(Math.random() * 0.22 + 0.04),
            alpha: Math.random() * 0.45 + 0.12,
            phase: Math.random() * Math.PI * 2,
            color: palette[Math.floor(Math.random() * palette.length)],
        }));
    };

    const draw = (now) => {
        if (!running) return;
        const delta = Math.min(40, now - last);
        last = now;
        context.clearRect(0, 0, width, height);
        for (const particle of particles) {
            particle.x += particle.speedX * delta * 0.5;
            particle.y += particle.speedY * delta * 0.5;
            particle.phase += delta * 0.001;
            if (particle.y < -12) {
                particle.y = height + 8;
                particle.x = Math.random() * width;
            }
            if (particle.x < -12) particle.x = width + 8;
            if (particle.x > width + 12) particle.x = -8;
            const flicker = particle.alpha * (0.68 + Math.sin(particle.phase) * 0.32);
            context.beginPath();
            context.fillStyle = `rgba(${particle.color},${flicker})`;
            context.arc(particle.x, particle.y, particle.radius, 0, Math.PI * 2);
            context.fill();
            if (particle.radius > 1.2) {
                context.beginPath();
                context.fillStyle = `rgba(${particle.color},${flicker * 0.08})`;
                context.arc(particle.x, particle.y, particle.radius * 5, 0, Math.PI * 2);
                context.fill();
            }
        }
        window.requestAnimationFrame(draw);
    };

    const start = () => {
        if (!running) return;
        last = performance.now();
        window.requestAnimationFrame(draw);
    };

    resize();
    window.addEventListener("resize", () => {
        window.clearTimeout(resize._timer);
        resize._timer = window.setTimeout(resize, 180);
    }, { passive: true });
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) {
            running = false;
        } else if (!running) {
            running = true;
            start();
        }
    });
    start();
})();
