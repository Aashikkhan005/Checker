/**
 * AI Government Scheme Finder - Client-Side Controller
 * Handles loading states, accessible tab switching, and Chart.js initialization.
 */

document.addEventListener("DOMContentLoaded", function () {
    initFormTabs();
    initSubmitLoadingState();
    initScoreChart();
    initModifyQueryButton();
    initTamilNaduCommunityToggle();
    initEducationLevelToggle();
    initPossibleToggle();
    initTooltips();
});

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
 * Handle Modify Query smooth scroll button without inline onclick handlers
 */
function initModifyQueryButton() {
    const modifyBtn = document.getElementById("modify-query-btn");
    if (modifyBtn) {
        modifyBtn.addEventListener("click", function () {
            window.scrollTo({ top: 0, behavior: "smooth" });
        });
    }
}

/**
 * Handle switching between NLP Free-Text Search and Structured Filter Form
 */
function initFormTabs() {
    const nlpTabBtn = document.getElementById("tab-nlp-btn");
    const structuredTabBtn = document.getElementById("tab-structured-btn");
    const nlpPane = document.getElementById("tab-nlp-pane");
    const structuredPane = document.getElementById("tab-structured-pane");

    if (!nlpTabBtn || !structuredTabBtn) return;

    nlpTabBtn.addEventListener("click", function () {
        setActiveTab("nlp");
    });

    structuredTabBtn.addEventListener("click", function () {
        setActiveTab("structured");
    });

    function setActiveTab(type) {
        if (type === "nlp") {
            nlpTabBtn.classList.add("active");
            nlpTabBtn.setAttribute("aria-selected", "true");
            structuredTabBtn.classList.remove("active");
            structuredTabBtn.setAttribute("aria-selected", "false");

            nlpPane.classList.remove("d-none");
            structuredPane.classList.add("d-none");
        } else {
            structuredTabBtn.classList.add("active");
            structuredTabBtn.setAttribute("aria-selected", "true");
            nlpTabBtn.classList.remove("active");
            nlpTabBtn.setAttribute("aria-selected", "false");

            structuredPane.classList.remove("d-none");
            nlpPane.classList.add("d-none");
        }
    }
}

/**
 * Show accessible loading state and disable submit buttons to prevent duplicate requests
 */
function initSubmitLoadingState() {
    const forms = document.querySelectorAll("form.scheme-search-form");

    forms.forEach(function (form) {
        form.addEventListener("submit", function () {
            const submitBtn = form.querySelector('button[type="submit"]');
            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerHTML = `
                    <span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>
                    Evaluating schemes...
                `;
            }
        });
    });
}

/**
 * Render Chart.js visualization from safe dataset attributes
 */
function initScoreChart() {
    const canvas = document.getElementById("scoreChart");
    if (!canvas || typeof Chart === "undefined") return;

    try {
        const rawLabels = canvas.getAttribute("data-labels");
        const rawScores = canvas.getAttribute("data-scores");

        if (!rawLabels || !rawScores) return;

        const labels = JSON.parse(rawLabels);
        const scores = JSON.parse(rawScores);

        if (!labels.length || !scores.length) return;

        new Chart(canvas, {
            type: "bar",
            data: {
                labels: labels,
                datasets: [
                    {
                        label: "Match Confidence Score (%)",
                        data: scores,
                        backgroundColor: "rgba(217, 119, 6, 0.85)",
                        borderColor: "rgba(180, 83, 9, 1)",
                        borderWidth: 1,
                        borderRadius: 6,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: true,
                scales: {
                    y: {
                        beginAtZero: true,
                        max: 100,
                        ticks: {
                            color: "#475569",
                            font: { family: "-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif" },
                        },
                        grid: { color: "#e2e8f0" },
                    },
                    x: {
                        ticks: {
                            color: "#475569",
                            maxRotation: 45,
                            minRotation: 0,
                            font: { family: "-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif" },
                        },
                        grid: { display: false },
                    },
                },
                plugins: {
                    legend: {
                        labels: {
                            color: "#0f172a",
                            font: { weight: "600" },
                        },
                    },
                    tooltip: {
                        callbacks: {
                            label: function (context) {
                                return ` Match Confidence: ${context.parsed.y}%`;
                            },
                        },
                    },
                },
            },
        });
    } catch (e) {
        console.warn("Could not initialize Scheme Chart:", e);
    }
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

/**
 * Handle conditional display for Education Level dropdown.
 * Show when Enrolled Student is Yes.
 */
function initEducationLevelToggle() {
    const studentSelect = document.getElementById("struct-student");
    const eduGroup = document.getElementById("education-level-group");
    const eduSelect = document.getElementById("struct-education-level");

    if (!studentSelect || !eduGroup) return;

    function updateVisibility(isUserChange = false) {
        const isStudent = (studentSelect.value || "").trim().toLowerCase() === "yes";
        if (isStudent) {
            eduGroup.classList.remove("d-none");
        } else {
            eduGroup.classList.add("d-none");
            if (isUserChange && eduSelect) {
                eduSelect.value = "";
            }
        }
    }

    studentSelect.addEventListener("change", function () {
        updateVisibility(true);
    });
    updateVisibility(false);
}

/**
 * Handle collapsible Possible Schemes section behind a toggle button
 */
function initPossibleToggle() {
    const toggleBtn = document.getElementById("toggle-possible-btn");
    const wrapper = document.getElementById("possible-schemes-wrapper");

    if (!toggleBtn || !wrapper) return;

    const count = toggleBtn.getAttribute("data-count") || "";

    toggleBtn.addEventListener("click", function () {
        const isCollapsed = wrapper.classList.contains("possible-collapsed");
        if (isCollapsed) {
            wrapper.classList.remove("possible-collapsed");
            toggleBtn.setAttribute("aria-expanded", "true");
            toggleBtn.textContent = "Hide additional schemes";
        } else {
            wrapper.classList.add("possible-collapsed");
            toggleBtn.setAttribute("aria-expanded", "false");
            toggleBtn.textContent = `Show ${count} more schemes that may apply (check the conditions)`;
        }
    });
}

