document.addEventListener("DOMContentLoaded", () => {
    // ---- Multi-theme system (8 themes, cycled by the navbar toggle) ----
    // The server renders body.theme-<name> (+ .light for light-based themes),
    // so the correct palette and logo are present even before JS runs.
    const THEMES = ["royal", "royal-bloom"];
    const LIGHT_THEMES = new Set(["royal-bloom"]);
    const THEME_COLORS = {
        royal: "#8b5cf6", "royal-bloom": "#9333ea"
    };

    const themeToggle = document.querySelector("[data-theme-toggle]");
    const body = document.body;
    const themeForm = document.querySelector("#theme-form");

    const getCurrentTheme = () => {
        for (const t of THEMES) {
            if (body.classList.contains("theme-" + t)) return t;
        }
        return "midnight";
    };

    // Favicon follows the active theme via the JSON map on the link tag.
    const faviconLink = document.querySelector('link[rel="icon"]');
    let faviconMap = {};
    try {
        faviconMap = JSON.parse(faviconLink?.dataset.favicons || "{}");
    } catch (e) {
        faviconMap = {};
    }
    const assetVersion = faviconLink?.dataset.assetVersion || "";

    const applyFavicon = () => {
        if (!faviconLink) return;
        const theme = getCurrentTheme();
        const href = faviconMap[theme];
        if (href) faviconLink.setAttribute("href", assetVersion ? href + "?v=" + assetVersion : href);
    };

    const applyTheme = (theme) => {
        for (const t of THEMES) body.classList.remove("theme-" + t);
        body.classList.add("theme-" + theme);
        body.classList.toggle("light", LIGHT_THEMES.has(theme));
        applyFavicon();
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta && THEME_COLORS[theme]) meta.setAttribute("content", THEME_COLORS[theme]);
    };

    applyFavicon();

    // Cookie-block detection: embedded previews in strict browsers (Brave
    // Shields, "block all cookies") cannot hold a session, so sign-in would
    // fail confusingly. Warn up-front with a fix suggestion instead.
    const cookieHint = document.querySelector("[data-cookie-hint]");
    if (cookieHint && cookieHint.hidden) {
        let cookiesUsable = false;
        try {
            document.cookie = "dh_cookie_test=1; SameSite=Lax; path=/";
            cookiesUsable = document.cookie.indexOf("dh_cookie_test=1") !== -1;
            document.cookie = "dh_cookie_test=; Max-Age=0; path=/";
        } catch (e) {
            cookiesUsable = false;
        }
        if (!cookiesUsable) cookieHint.hidden = false;
    }

    if (themeToggle) {
        themeToggle.addEventListener("click", () => {
            const current = getCurrentTheme();
            const next = THEMES[(THEMES.indexOf(current) + 1) % THEMES.length];
            applyTheme(next);
            themeToggle.title = next.charAt(0).toUpperCase() + next.slice(1) + " — click to cycle";

            // Signed-in pages persist server-side via the hidden form;
            // auth pages only cycle locally (the account theme applies at login).
            if (themeForm) {
                const input = themeForm.querySelector('input[name="theme"]');
                if (input) input.value = next;
                themeForm.submit();
            }
        });
    }

    // Login forms: always start fresh. Browsers/password managers may restore
    // form values after page load, so clear them again on pageshow/visibility changes.
    const loginForms = [...document.querySelectorAll(".login-mode-form")];
    const loginInputs = [...document.querySelectorAll(".login-mode-form input")];

    function clearLoginFields(force = false) {
        loginForms.forEach((form) => {
            form.reset();
            form.querySelectorAll("input").forEach((input) => {
                // Keep the CSRF token intact.
                if (input.name === "csrf_token") return;
                // Don't interrupt the user if they are already typing.
                if (force || document.activeElement !== input) {
                    input.value = "";
                    input.removeAttribute("value");
                }
            });
        });
    }

    if (loginForms.length) {
        clearLoginFields(true);
        window.addEventListener("pageshow", () => {
            clearLoginFields(true);
            setTimeout(() => clearLoginFields(false), 150);
            setTimeout(() => clearLoginFields(false), 600);
            setTimeout(() => clearLoginFields(false), 1500);
        });

        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "visible") clearLoginFields(false);
        });

        // Switching between Password and PIN should never carry values across.
        document.querySelectorAll("[data-login-mode]").forEach((button) => {
            button.addEventListener("click", () => clearLoginFields(true));
        });
    }

    // Toasts
    document.querySelectorAll(".toast").forEach((toast) => {
        setTimeout(() => {
            toast.style.opacity = "0";
            toast.style.transform = "translateX(20px)";
            setTimeout(() => toast.remove(), 250);
        }, 3300);
    });

    // Delete confirmation
    document.querySelectorAll("[data-delete]").forEach((button) => {
        button.addEventListener("click", (event) => {
            const message = button.dataset.delete || "Delete this deadline?";
            if (!window.confirm(message)) {
                event.preventDefault();
            }
        });
    });

    // Deadline search, category, filters and sorting
    const search = document.querySelector("[data-search]");
    const categoryPills = [...document.querySelectorAll("[data-category]")];
    const priority = document.querySelector("[data-priority]");
    const status = document.querySelector("[data-status]");
    const sort = document.querySelector("[data-sort]");
    const cards = [...document.querySelectorAll("[data-deadline-card]")];
    const emptyFilter = document.querySelector("[data-filter-empty]");
    const resultCount = document.querySelector("[data-result-count]");
    const clearSearch = document.querySelector("[data-clear-search]");
    const clearFilters = document.querySelector("[data-clear-filters]");
    const activeFilters = document.querySelector("[data-active-filters]");

    let selectedCategory = "All";

    function updateActiveFilters() {
        if (!activeFilters || !clearFilters) return;

        const chips = [];
        const query = (search?.value || "").trim();

        if (query) chips.push(`<span class="active-filter-chip">Search: ${escapeHtml(query)}</span>`);
        if (selectedCategory !== "All") chips.push(`<span class="active-filter-chip">Category: ${selectedCategory}</span>`);
        if (priority?.value !== "All") chips.push(`<span class="active-filter-chip">Priority: ${priority.value}</span>`);
        if (status?.value !== "All") chips.push(`<span class="active-filter-chip">Status: ${status.value}</span>`);

        activeFilters.innerHTML = chips.join("");
        activeFilters.hidden = chips.length === 0;
        clearFilters.hidden = chips.length === 0;
        if (clearSearch) clearSearch.hidden = !query;
    }

    function filterCards() {
        const query = (search?.value || "").toLowerCase().trim();
        const categoryValue = selectedCategory;
        const priorityValue = priority?.value || "All";
        const statusValue = status?.value || "All";
        let visibleCount = 0;

        cards.forEach((card) => {
            const title = (card.dataset.title || "").toLowerCase();
            const cardCategory = card.dataset.category || "";
            const cardPriority = card.dataset.priority || "";
            const cardStatus = card.dataset.status || "";
            const isCompleted = cardStatus === "Completed";
            const isOverdue = cardStatus === "Overdue";
            const isToday = cardStatus === "Due Today";
            const isPending = !isCompleted;

            const matchesSearch =
                title.includes(query) ||
                cardCategory.toLowerCase().includes(query) ||
                cardPriority.toLowerCase().includes(query);

            const matches =
                matchesSearch &&
                (categoryValue === "All" || cardCategory === categoryValue) &&
                (priorityValue === "All" || cardPriority === priorityValue) &&
                (statusValue === "All" ||
                    (statusValue === "Pending" && isPending) ||
                    (statusValue === "Completed" && isCompleted) ||
                    (statusValue === "Overdue" && isOverdue) ||
                    (statusValue === "Due Today" && isToday));

            card.hidden = !matches;
            if (matches) visibleCount++;
        });

        if (resultCount) {
            resultCount.textContent = `${visibleCount} deadline${visibleCount === 1 ? "" : "s"}${visibleCount !== cards.length ? ` of ${cards.length}` : ""}`;
        }

        // The filter empty state appears only when there are real cards but none match.
        if (emptyFilter) {
            emptyFilter.hidden = !(cards.length > 0 && visibleCount === 0);
        }

        updateActiveFilters();
    }

    function escapeHtml(value) {
        const div = document.createElement("div");
        div.textContent = value;
        return div.innerHTML;
    }

    categoryPills.forEach((pill) => {
        pill.addEventListener("click", () => {
            selectedCategory = pill.dataset.category || "All";
            categoryPills.forEach((item) => item.classList.toggle("active", item === pill));
            filterCards();
        });
    });

    [search, priority, status].forEach((element) => {
        element?.addEventListener("input", filterCards);
        element?.addEventListener("change", filterCards);
    });

    clearSearch?.addEventListener("click", () => {
        if (!search) return;
        search.value = "";
        search.focus();
        filterCards();
    });

    clearFilters?.addEventListener("click", () => {
        if (search) search.value = "";
        selectedCategory = "All";
        categoryPills.forEach((pill) => pill.classList.toggle("active", pill.dataset.category === "All"));
        if (priority) priority.value = "All";
        if (status) status.value = "All";
        filterCards();
    });

    sort?.addEventListener("change", () => {
        const list = document.querySelector("[data-deadline-list]");
        if (!list) return;

        const cardsForSort = [...list.querySelectorAll("[data-deadline-card]")];

        cardsForSort.sort((a, b) => {
            const option = sort.value;

            if (option === "date-asc") {
                return a.dataset.date.localeCompare(b.dataset.date);
            }
            if (option === "date-desc") {
                return b.dataset.date.localeCompare(a.dataset.date);
            }
            if (option === "priority") {
                const order = { High: 0, Medium: 1, Low: 2 };
                return (order[a.dataset.priority] ?? 9) - (order[b.dataset.priority] ?? 9);
            }
            if (option === "title") {
                return a.dataset.title.localeCompare(b.dataset.title);
            }
            return 0;
        });

        cardsForSort.forEach((card) => list.appendChild(card));
        if (emptyFilter) list.appendChild(emptyFilter);
        filterCards();
    });

    // Dashboard statistic cards: make each card perform its intended action.
    document.querySelectorAll("[data-stat-filter]").forEach(card => {
        card.addEventListener("click", () => {
            const filter = card.dataset.statFilter || "All";

            if (status) {
                status.value = filter === "Pending" ? "Pending" : filter === "Completed" ? "Completed" : "All";
            }

            if (filter === "All") {
                selectedCategory = "All";
                categoryPills.forEach(pill => pill.classList.toggle("active", pill.dataset.category === "All"));
                if (priority) priority.value = "All";
                if (search) search.value = "";
            }

            filterCards();
            document.querySelector("#deadlines")?.scrollIntoView({ behavior: "smooth", block: "start" });
        });
    });

    // Initial state
    filterCards();

    // Calendar modal + mini calendar
    const calendarModal = document.querySelector("[data-calendar-modal]");
    const openCalendarButtons = document.querySelectorAll("[data-open-calendar]");
    const closeCalendarButtons = document.querySelectorAll("[data-close-calendar]");
    const fullCalendarRoot = document.querySelector("[data-calendar]");
    const miniCalendarRoot = document.querySelector("[data-mini-calendar]");

    function escapeHtml(value) {
        const div = document.createElement("div");
        div.textContent = value;
        return div.innerHTML;
    }

    function priorityClass(priority, completed) {
        if (completed) return "event-completed";
        return `event-${String(priority || "Medium").toLowerCase()}`;
    }

    function priorityDotClass(priority, completed) {
        if (completed) return "completed";
        return String(priority || "Medium").toLowerCase();
    }

    function openCalendarModal() {
        if (!calendarModal) return;
        calendarModal.classList.add("show");
        calendarModal.setAttribute("aria-hidden", "false");
        document.body.classList.add("calendar-modal-open");
    }

    function closeCalendarModal() {
        if (!calendarModal) return;
        calendarModal.classList.remove("show");
        calendarModal.setAttribute("aria-hidden", "true");
        document.body.classList.remove("calendar-modal-open");
    }

    openCalendarButtons.forEach(button => button.addEventListener("click", event => {
        if (calendarModal) event.preventDefault();
        openCalendarModal();
    }));
    closeCalendarButtons.forEach(button => button.addEventListener("click", closeCalendarModal));
    document.addEventListener("keydown", event => {
        if (event.key === "Escape") closeCalendarModal();
    });

    if (fullCalendarRoot) {
        const events = JSON.parse(fullCalendarRoot.dataset.events || "[]");
        const grid = fullCalendarRoot.querySelector(".calendar-grid");
        const title = fullCalendarRoot.querySelector("[data-calendar-title]");
        const selectedPanel = fullCalendarRoot.querySelector("[data-selected-date]");
        const selectedTitle = fullCalendarRoot.querySelector("[data-selected-title]");
        const selectedList = fullCalendarRoot.querySelector("[data-selected-list]");
        const prev = fullCalendarRoot.querySelector("[data-prev]");
        const next = fullCalendarRoot.querySelector("[data-next]");
        const todayButton = fullCalendarRoot.querySelector("[data-today]");

        let current = new Date();
        current.setDate(1);

        const pad = n => String(n).padStart(2, "0");
        const iso = (year, month, day) => `${year}-${pad(month + 1)}-${pad(day)}`;
        const getEventsForDate = key => events.filter(event => event.due_date === key);

        function renderCalendar() {
            const year = current.getFullYear();
            const month = current.getMonth();
            title.textContent = current.toLocaleDateString(undefined, { month: "long", year: "numeric" });
            grid.innerHTML = "";

            ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].forEach(day => {
                const el = document.createElement("div");
                el.className = "calendar-weekday";
                el.textContent = day;
                grid.appendChild(el);
            });

            const firstDay = new Date(year, month, 1).getDay();
            const daysInMonth = new Date(year, month + 1, 0).getDate();
            const prevMonthDays = new Date(year, month, 0).getDate();

            for (let i = firstDay - 1; i >= 0; i--) {
                grid.appendChild(createDay(year, month - 1, prevMonthDays - i, true));
            }
            for (let day = 1; day <= daysInMonth; day++) {
                grid.appendChild(createDay(year, month, day, false));
            }

            const totalCells = grid.children.length - 7;
            const remaining = (7 - (totalCells % 7)) % 7;
            for (let day = 1; day <= remaining; day++) {
                grid.appendChild(createDay(year, month + 1, day, true));
            }
        }

        function createDay(year, month, day, otherMonth) {
            const actualDate = new Date(year, month, day);
            const key = iso(actualDate.getFullYear(), actualDate.getMonth(), actualDate.getDate());
            const cell = document.createElement("button");
            cell.type = "button";
            cell.className = "calendar-day";
            if (otherMonth) cell.classList.add("other-month");

            const now = new Date();
            const todayKey = iso(now.getFullYear(), now.getMonth(), now.getDate());
            if (key === todayKey) cell.classList.add("today");

            const number = document.createElement("div");
            number.className = "day-number";
            number.textContent = day;
            cell.appendChild(number);

            const dayEvents = getEventsForDate(key);
            if (dayEvents.length) {
                const dots = document.createElement("div");
                dots.className = "calendar-dots";
                dayEvents.slice(0, 4).forEach(event => {
                    const dot = document.createElement("span");
                    dot.className = `calendar-dot ${priorityDotClass(event.priority, event.completed)}`;
                    dot.title = `${event.title} · ${event.priority}`;
                    dots.appendChild(dot);
                });
                cell.appendChild(dots);

                const label = document.createElement("div");
                label.className = "calendar-event-count";
                label.textContent = dayEvents.length === 1 ? "1 deadline" : `${dayEvents.length} deadlines`;
                cell.appendChild(label);
            }

            cell.addEventListener("click", () => showDate(key));
            return cell;
        }

        function showDate(key) {
            const dayEvents = getEventsForDate(key);
            selectedPanel.classList.add("show");
            selectedTitle.textContent = new Date(`${key}T00:00:00`).toLocaleDateString(undefined, {
                weekday: "long", month: "long", day: "numeric", year: "numeric"
            });
            selectedList.innerHTML = "";

            if (!dayEvents.length) {
                selectedList.innerHTML = `<div class="reminder-empty">No deadlines on this date.</div>`;
                return;
            }

            dayEvents.forEach(event => {
                const wrapper = document.createElement("a");
                wrapper.className = "reminder-item";
                wrapper.href = `/edit/${event.id}`;
                wrapper.innerHTML = `
                    <div class="reminder-top">
                        <span class="calendar-event-dot ${priorityDotClass(event.priority, event.completed)}"></span>
                        <span class="reminder-title">${escapeHtml(event.title)}</span>
                    </div>
                    <div class="reminder-meta">
                        ${escapeHtml(event.category)} · ${escapeHtml(event.priority)} · ${escapeHtml(event.status)}
                    </div>`;
                selectedList.appendChild(wrapper);
            });
        }

        prev?.addEventListener("click", () => {
            current.setMonth(current.getMonth() - 1);
            renderCalendar();
        });
        next?.addEventListener("click", () => {
            current.setMonth(current.getMonth() + 1);
            renderCalendar();
        });
        todayButton?.addEventListener("click", () => {
            current = new Date();
            current.setDate(1);
            renderCalendar();
            const now = new Date();
            showDate(iso(now.getFullYear(), now.getMonth(), now.getDate()));
        });

        renderCalendar();
    }

    if (miniCalendarRoot) {
        const events = JSON.parse(miniCalendarRoot.dataset.events || "[]");
        const grid = miniCalendarRoot.querySelector("[data-mini-grid]");
        const title = miniCalendarRoot.querySelector("[data-mini-title]");
        const prev = miniCalendarRoot.querySelector("[data-mini-prev]");
        const next = miniCalendarRoot.querySelector("[data-mini-next]");
        let current = new Date();
        current.setDate(1);

        const pad = n => String(n).padStart(2, "0");
        const iso = (year, month, day) => `${year}-${pad(month + 1)}-${pad(day)}`;

        function renderMiniCalendar() {
            const year = current.getFullYear();
            const month = current.getMonth();
            title.textContent = current.toLocaleDateString(undefined, { month: "short", year: "numeric" });
            grid.innerHTML = "";

            const firstDay = new Date(year, month, 1).getDay();
            const daysInMonth = new Date(year, month + 1, 0).getDate();
            const prevMonthDays = new Date(year, month, 0).getDate();

            for (let i = firstDay - 1; i >= 0; i--) createMiniDay(year, month - 1, prevMonthDays - i, true);
            for (let day = 1; day <= daysInMonth; day++) createMiniDay(year, month, day, false);
            const used = firstDay + daysInMonth;
            for (let day = 1; day <= (7 - (used % 7)) % 7; day++) createMiniDay(year, month + 1, day, true);
        }

        function createMiniDay(year, month, day, otherMonth) {
            const date = new Date(year, month, day);
            const key = iso(date.getFullYear(), date.getMonth(), date.getDate());
            const cell = document.createElement("button");
            cell.type = "button";
            cell.className = "mini-calendar-day";
            if (otherMonth) cell.classList.add("other-month");

            const now = new Date();
            if (key === iso(now.getFullYear(), now.getMonth(), now.getDate())) cell.classList.add("today");

            const number = document.createElement("span");
            number.textContent = day;
            cell.appendChild(number);

            const dayEvents = events.filter(event => event.due_date === key);
            if (dayEvents.length) {
                const dots = document.createElement("span");
                dots.className = "mini-day-dots";
                dayEvents.slice(0, 3).forEach(event => {
                    const dot = document.createElement("i");
                    dot.className = `mini-dot ${priorityDotClass(event.priority, event.completed)}`;
                    dots.appendChild(dot);
                });
                cell.appendChild(dots);
            }

            cell.addEventListener("click", () => {
                openCalendarModal();
                if (fullCalendarRoot) {
                    const fullTitle = fullCalendarRoot.querySelector("[data-calendar-title]");
                    if (fullTitle) fullTitle.scrollIntoView({ block: "nearest" });
                    const dateButton = [...fullCalendarRoot.querySelectorAll(".calendar-day")]
                        .find(button => button.querySelector(".day-number")?.textContent === String(day) && !otherMonth);
                    dateButton?.click();
                }
            });
            grid.appendChild(cell);
        }

        prev?.addEventListener("click", event => {
            event.stopPropagation();
            current.setMonth(current.getMonth() - 1);
            renderMiniCalendar();
        });
        next?.addEventListener("click", event => {
            event.stopPropagation();
            current.setMonth(current.getMonth() + 1);
            renderMiniCalendar();
        });

        renderMiniCalendar();
    }


    // Warn before leaving forms that contain unsaved changes.
    const unsavedForms = [...document.querySelectorAll("form[data-unsaved]")];
    let allowFormNavigation = false;
    unsavedForms.forEach(form => {
        let dirty = false;
        form.querySelectorAll("input, select, textarea").forEach(input => {
            input.addEventListener("input", () => { dirty = true; });
            input.addEventListener("change", () => { dirty = true; });
        });
        form.addEventListener("submit", () => {
            dirty = false;
            allowFormNavigation = true;
        });
        window.addEventListener("beforeunload", event => {
            if (dirty && !allowFormNavigation) {
                event.preventDefault();
                event.returnValue = "";
            }
        });
    });

    // Notes: lightweight editor with debounced server auto-save.
    const noteEditor = document.querySelector("[data-note-editor]");
    if (noteEditor) {
        const content = noteEditor.querySelector("[data-note-content]");
        const contentInput = noteEditor.querySelector("[data-note-content-input]");
        const titleInput = noteEditor.querySelector(".note-title-input");
        const saveStatus = document.querySelector("[data-note-save-status]");
        const saveTime = document.querySelector("[data-note-save-time]");
        let saveTimer = null;
        let saveRequest = null;

        const syncContent = () => {
            if (contentInput) contentInput.value = content?.innerHTML || "";
        };

        const setStatus = (text, state = "") => {
            if (!saveStatus) return;
            saveStatus.textContent = text;
            saveStatus.className = `note-save-status ${state}`.trim();
        };

        const saveNote = async () => {
            syncContent();
            setStatus("Saving…", "saving");
            if (saveRequest) saveRequest.abort();
            saveRequest = new AbortController();

            try {
                const csrfInput = noteEditor.querySelector('input[name="csrf_token"]');
                const params = new URLSearchParams({
                    title: titleInput?.value.trim() || "Untitled",
                    content: contentInput?.value || ""
                });
                if (csrfInput) params.append("csrf_token", csrfInput.value);

                const response = await fetch(noteEditor.action, {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                        "X-Requested-With": "XMLHttpRequest"
                    },
                    body: params,
                    signal: saveRequest.signal
                });

                if (!response.ok) throw new Error("Save failed");
                const data = await response.json();
                setStatus("✓ Saved", "saved");
                if (saveTime && data.saved_at) {
                    saveTime.textContent = `Last saved ${data.saved_at.replace("T", " ")}`;
                }
            } catch (error) {
                if (error.name !== "AbortError") setStatus("⚠ Save failed — use Save by pressing Ctrl+S", "error");
            }
        };

        const scheduleSave = () => {
            setStatus("Unsaved changes…", "dirty");
            clearTimeout(saveTimer);
            saveTimer = setTimeout(saveNote, 700);
        };

        content?.addEventListener("input", scheduleSave);
        titleInput?.addEventListener("input", scheduleSave);

        document.querySelectorAll("[data-note-command]").forEach(button => {
            button.addEventListener("mousedown", event => event.preventDefault());
            button.addEventListener("click", () => {
                content?.focus();
                const command = button.dataset.noteCommand;
                const value = button.dataset.noteValue || null;
                if (command === "formatBlock") {
                    document.execCommand(command, false, `<${value}>`);
                } else {
                    document.execCommand(command, false, value);
                }
                scheduleSave();
            });
        });

        noteEditor.addEventListener("submit", () => syncContent());
        document.addEventListener("keydown", event => {
            if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
                if (!noteEditor) return;
                event.preventDefault();
                clearTimeout(saveTimer);
                saveNote();
            }
        });
    }

    // Keyboard shortcuts: only trigger when the user is not typing in a field.
    document.addEventListener("keydown", event => {
        const tag = document.activeElement?.tagName;
        const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(tag) ||
            document.activeElement?.isContentEditable;

        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" && !typing) {
            const searchInput = document.querySelector("[data-search], .notes-search input");
            if (searchInput) {
                event.preventDefault();
                searchInput.focus();
            }
        }

        if (event.key.toLowerCase() === "n" && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) {
            const newNote = document.querySelector("form[action$='/notes/new']");
            if (newNote) {
                event.preventDefault();
                newNote.submit();
            }
        }
    });

});

// Login: switch between password and PIN authentication without retaining old credentials.
(() => {
    const tabs = [...document.querySelectorAll("[data-login-mode]")];
    const forms = [...document.querySelectorAll("[data-login-form]")];
    if (!tabs.length || !forms.length) return;

    const showMode = (mode) => {
        tabs.forEach(tab => tab.classList.toggle("active", tab.dataset.loginMode === mode));
        forms.forEach(form => {
            form.hidden = form.dataset.loginForm !== mode;
            if (form.hidden) {
                form.querySelectorAll("input").forEach(input => {
                    if (input.name === "csrf_token") return;
                    if (input.name !== "email" || !input.value) input.value = "";
                });
            }
        });
    };

    tabs.forEach(tab => tab.addEventListener("click", () => showMode(tab.dataset.loginMode)));

    // Always start a fresh login attempt with empty credentials, including
    // when the browser restores the page from its back/forward cache.
    const clearLoginFields = () => {
        forms.forEach(form => {
            form.querySelectorAll("input[type=\"email\"], input[type=\"password\"], input[name=\"pin\"]").forEach(input => {
                input.value = "";
            });
        });
    };

    window.addEventListener("pageshow", clearLoginFields);
    clearLoginFields();
})();
