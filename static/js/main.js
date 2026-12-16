/**
 * Checker 2.0 - Client-Side Progressive Enhancement Controller
 * Handles reduced-motion-safe focus/scroll, loading states, TN community toggle, and tooltips.
 */

document.addEventListener("DOMContentLoaded", function () {
    initSubmitLoadingState();
    initModifyQueryButton();
    initPostLoadFocus();
    initTamilNaduCommunityToggle();
    initTooltips();
});

function prefersReducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
}

/**
 * Initialize Bootstrap tooltips for relevance aids and accessible hints
 */
function initTooltips() {
    if (typeof bootstrap !== "undefined" && bootstrap.Tooltip) {
        const tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
        tooltipTriggerList.map(function (tooltipTriggerEl) {
            return new bootstrap.Tooltip(tooltipTriggerEl);
        });
    }
}

/**
 * Handle Modify Query / Edit details buttons to open the collapsed form disclosure and focus its first field
 */
function initModifyQueryButton() {
    function openFormAndFocus(event) {
        const scrollBehavior = prefersReducedMotion() ? "auto" : "smooth";
        const disclosure = document.getElementById("search-form-disclosure");
        if (disclosure) {
            if (event) event.preventDefault();
            disclosure.open = true;
            disclosure.scrollIntoView({ behavior: scrollBehavior, block: "start" });
            const firstField = document.getElementById("struct-state");
            if (firstField) {
                firstField.focus({ preventScroll: true });
            }
            return;
        }
        window.scrollTo({ top: 0, behavior: scrollBehavior });
    }

    const modifyBtn = document.getElementById("modify-query-btn");
    if (modifyBtn) {
        modifyBtn.addEventListener("click", openFormAndFocus);
    }

    const editLink = document.getElementById("edit-details-link");
    if (editLink) {
        editLink.addEventListener("click", openFormAndFocus);
    }
}

/**
 * Move focus to validation summary, updated tier heading, or initial results heading
 * without forcing focus when the active paginated tier cannot be safely distinguished.
 */
function initPostLoadFocus() {
    const validationSummary = document.getElementById("validation-summary");
    if (validationSummary) {
        validationSummary.focus({ preventScroll: true });
        return;
    }

    const resultsHeading = document.getElementById("results-heading");
    if (!resultsHeading) return;

    const likelyPage = parseInt(resultsHeading.getAttribute("data-likely-page") || "1", 10);
    const possiblePage = parseInt(resultsHeading.getAttribute("data-possible-page") || "1", 10);
    const scrollBehavior = prefersReducedMotion() ? "auto" : "smooth";

    if (likelyPage > 1 && possiblePage === 1) {
        const likelyHeading = document.getElementById("likely-eligible-schemes-heading");
        if (likelyHeading) {
            likelyHeading.scrollIntoView({ behavior: scrollBehavior, block: "start" });
            likelyHeading.focus({ preventScroll: true });
        }
        return;
    }

    if (possiblePage > 1 && likelyPage === 1) {
        const possibleHeading = document.getElementById("possible-schemes-heading");
        if (possibleHeading) {
            possibleHeading.scrollIntoView({ behavior: scrollBehavior, block: "start" });
            possibleHeading.focus({ preventScroll: true });
        }
        return;
    }

    if (likelyPage === 1 && possiblePage === 1) {
        resultsHeading.focus({ preventScroll: true });
    }
}

/**
 * Show accessible loading state, prevent accidental double submissions, and restore on pageshow
 */
function initSubmitLoadingState() {
    const forms = document.querySelectorAll("form.scheme-search-form, .results-pager form");
    const trackedButtons = [];

    forms.forEach(function (form) {
        const submitBtn = form.querySelector('button[type="submit"]');
        if (submitBtn) {
            trackedButtons.push({ btn: submitBtn, originalHtml: submitBtn.innerHTML });
        }

        form.addEventListener("submit", function (event) {
            if (!submitBtn) return;
            if (submitBtn.disabled) {
                event.preventDefault();
                return;
            }
            const formTypeInput = form.querySelector('input[name="form_type"]');
            let pendingText = "Checking scheme conditions\u2026";
            if (form.closest(".results-pager")) {
                pendingText = "Loading this page\u2026";
            } else if (formTypeInput && formTypeInput.value === "prefill") {
                pendingText = "Reading your description\u2026";
            }
            submitBtn.disabled = true;
            submitBtn.innerHTML = `
                <span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>
                ${pendingText}
            `;
        });
    });

    window.addEventListener("pageshow", function () {
        trackedButtons.forEach(function (entry) {
            entry.btn.disabled = false;
            entry.btn.innerHTML = entry.originalHtml;
        });
    });
}

/**
 * Handle conditional display and required validation for Tamil Nadu community dropdown
 * and Category dropdown. When Tamil Nadu is selected, Category is hidden and derived from Community.
 */
function initTamilNaduCommunityToggle() {
    const stateSelect = document.getElementById("struct-state");
    const tnGroup = document.getElementById("tn-community-group");
    const commSelect = document.getElementById("struct-community");
    const catGroup = document.getElementById("category-group");
    const catSelect = document.getElementById("struct-category");

    if (!stateSelect || !tnGroup || !commSelect) return;

    function updateVisibility(isUserChange = false) {
        const selected = (stateSelect.value || "").trim().toLowerCase();
        if (selected === "tamil nadu") {
            tnGroup.classList.remove("d-none");
            commSelect.required = true;
            if (catGroup && catSelect) {
                catGroup.classList.add("d-none");
                catSelect.required = false;
                if (isUserChange) catSelect.value = "";
            }
        } else {
            tnGroup.classList.add("d-none");
            commSelect.required = false;
            if (isUserChange) commSelect.value = "";
            if (catGroup && catSelect) {
                catGroup.classList.remove("d-none");
                catSelect.required = true;
            }
        }
    }

    stateSelect.addEventListener("change", function () {
        updateVisibility(true);
    });
    updateVisibility(false);
}

