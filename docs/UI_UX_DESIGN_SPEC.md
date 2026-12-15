# Checker 2.0 — experience and visual design specification

Phase 5.1–5.3 · refined in Phase 5.3A · 15 December 2026 · Design only

**Direction: civic clarity, with modern software precision.** Warm paper, deep green ink, editorial typography and clear evidence lists. The product helps people understand their options; it does not pronounce government approval. Use generous space around decisions and compact, readable information beneath them. Distinction comes from typography, proportion and explanation, not decorative effects.

Deliverables: this implementation specification plus [desktop discovery](design/desktop-discovery.svg), [desktop results](design/desktop-results.svg), [mobile discovery](design/mobile-discovery.svg) and [mobile results](design/mobile-results.svg). Concepts contain explicitly fictional sample content, not scheme judgments. They are static composition studies; the written specifications govern behavior, accessibility and long-content cases.

## 1. Audit scope and evidence

Inspected the two user-facing templates, custom CSS/JS, relevant route handlers, response assembly, profile/request schemas, extended eligibility parsing and CSP configuration. No ML training files or large scheme datasets were inspected. Findings are source-based; no browser-rendered production audit, device usability study or screen-reader conformance assessment was performed. Responsive risks below require visual verification during implementation.

| Priority | Actual source evidence | Consequence and design response |
| --- | --- | --- |
| P0 | `templates/index.html`, Possible section; `.possible-collapsed` in `static/css/style.css`; `initPossibleToggle` in `static/js/main.js` | Possible results are CSS-hidden when Likely results exist and require JS to reveal. Replace with native open `<details>` or an always-visible section; uncertainty must remain discoverable without JS. |
| P0 | `.btn-primary-custom`: white text on `#D97706` | Computed contrast is 3.19:1, below normal-text AA. Replace with white on forest green, 8.33:1. |
| P0 | Zero-results copy: “Based on statutory criteria…” and “Try adjusting income thresholds” | Overstates rule completeness and may encourage changed facts. Use “We couldn’t identify matches from the information available. Check your details and confirm options on official sources.” |
| P0 | `app/schemas.py:RecommendationRequest`, `app/models.py:UserProfile`, API constructor in `app/routes.py` versus HTML structured constructor | Academic percentage/CGPA, landholding and residency years exist in model/API/rules, but not the HTML POST path, profile summary or pagination payload. Do not put working-looking inputs into the shipping form until that integration exists. See §5. |
| P0 | Truthy-only disability/BPL/minority/widow/senior/farmer/rural profile pills | Explicit No, Urban and Unknown are omitted. Replace pills with an expandable definition list showing all submitted answers distinctly. |
| P1 | Full form, nested card, external white container, repeated shadows and rounded panels | Repeated containment obscures hierarchy. One form surface; rule-separated result articles; shade only information requiring attention. |
| P1 | Likely/Possible markup duplicated in `index.html` | Different detail coverage: Likely shows application process while Possible lacks equivalent process presentation. One shared result macro with identical information availability. |
| P1 | Every result exposes long overview/benefits/documents before decisions/actions | Makes comparison and pagination expensive. Compact overview and one explanation preview; expandable full details. Never truncate the only copy of a requirement. |
| P1 | Both forms `novalidate`; only generic server `gate_message` below form; submit listener disables immediately | No inline correction map; invalid forms can appear to be processing. Use client validation as enhancement with existing server gate retained, error summary before fields and focus recovery. |
| P1 | Prefill handler maps selected basic fields; parser can extract more; loader always says “Evaluating schemes…” | Description is a prefill helper, not an AI chat. Say “Reading your description…” and then ask the applicant to check visible fields. Do not imply all extracted details survived. |
| P1 | `audit_date` derives from `last_verified`, rendered as “Updated” | Date alone cannot establish official verification or freshness. Use “Catalog review date” only when present plus a universal source-check caveat. |
| P1 | Tiny `.field-hint` 0.72rem and `.scheme-footer-note` 0.78rem; small Bootstrap selects/buttons | Critical qualifications and controls can be hard to read/tap. Use 14px minimum supporting text, 16px inputs, 44px targets. |
| P1 | No reduced-motion rule; card translate on hover and smooth-scroll JS | Introduce motion tokens and reduced-motion override. Static articles must not look draggable/clickable. |
| P2 | Template title/header/footer say “Government Scheme Finder”, flag/emoji symbols, gradient hero | Identity is generic and government affiliation could be inferred. Adopt Checker wordmark and explicitly independent positioning, no official seal/flag badge. |
| P2 | `initFormTabs` and `initScoreChart` target absent template IDs; Chart.js still loaded | Dead interface scaffolding and unused vendor payload. Future implementation may remove proven-unused hooks/dependency after targeted checks. Do not add a percentage-confidence chart. |
| P2 | No actual result keyword filter, category facets, detail route or navigation menu | Avoid inventing global search, route-backed details or accounts. Optional visible-page filtering can be frontend-only and must declare its limited scope. |
| Preserve | Skip link, labels, three-valued optional selects, POST pagination, CSRF tokens, `safe_markdown`, sanitized links and CSP | Keep these foundations. The new presentation must improve their usability, not bypass them. |

### Existing information architecture

- `GET /`: discovery/form page. `POST /`: prefill, validation and recommendations in the same template. This remains one route, with view states rather than a multipage wizard.
- `POST /api/recommend`: JSON, bounded paging (1–50 items), extended fields; **not** a new visual page. It uses a different minimum-profile gate than HTML. Do not switch transport merely to expose fields.
- HTML recommendations: two independently paginated tiers, 20 per page. Retain both counters. `total_ineligible` is available, but individual rejected results are not passed to the HTML template.
- Errors: existing `error.html` handles 400/CSRF, 404, 413, 429 and 500. No existing scheme-detail, account, favorites, saved-profile, multilingual or application-tracking route.
- Privacy implementation today: CSRF-protected POST pagination repeats profile fields in hidden inputs; `/` GET query strings are redirected away; HTML/API responses use no-store/no-referrer. Do **not** describe this as encrypted server-side profile storage or promise profiles never enter page HTML.

## 2. Visual identity

**Personality:** considered, plainspoken, patient, precise. A helpful reference librarian rather than a financial dashboard or chatbot. Avoid “AI-powered approval”, eligibility percentages, celebratory confetti, ranking medals and invented usage statistics.

**Wordmark:** “Checker”, 26/32px Arial Bold with system-sans fallbacks; upright, sentence case. A custom 32×32px forest tile (8px radius) contains an open record bracket and a smaller offset indexing bracket, drawn as 2px vector strokes. The large bracket runs from (22,8) through (10,8), (10,24) to (22,24); the small bracket runs (18,13), (25,13), (25,19), (18,19). Clear space8px; mark-to-wordmark gap12px. Minimum symbol size24px with proportional strokes. Use the wordmark alongside the mark in navigation. It suggests checking a record, not official certification. Never use an official seal, shield or approval tick as the brand mark.

**Copy system:** sentence case; “Your details”, “Find schemes”, “Check these conditions”, “Official information”. Prefer “you” to “citizen”; keep formal scheme names unchanged. Spell out uncommon abbreviations at first mention. No automatic localization claims; `lang=en` remains until translated content exists.

### Semantic color tokens

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `--page` | `#F6F5EF` | `#101C16` | Full-page ground |
| `--surface` | `#FFFFFF` | `#15251E` | Form and expanded detail |
| `--surface-muted` | `#ECEFE7` | `#20352A` | Static supporting area |
| `--ink` | `#182D25` | `#E9EEE8` | Primary text |
| `--ink-secondary` | `#52645B` | `#B5C3B7` | Descriptions and metadata |
| `--brand` | `#155848` | `#ACD8BC` | Primary button fill, links |
| `--on-brand` | `#FFFFFF` | `#15251E` | Primary button text |
| `--brand-hover` | `#104638` | `#C3E5CE` | Hover fill |
| `--brand-active` | `#0D392E` | `#93C9A7` | Pressed fill |
| `--line` | `#D7DDD3` | `#3C5144` | Decorative separators, not input boundaries |
| `--control-line` | `#77857B` | `#8CA393` | Input boundary and interactive outline |
| `--positive` / `--positive-bg` | `#155848` / `#E8F2EB` | `#B7DDC3` / `#213D2F` | Likely label only; never verification badge |
| `--uncertain` / `--uncertain-bg` | `#775514` / `#FFF3D6` | `#F0D28E` / `#3E321B` | Possible and review-needed information |
| `--danger` / `--danger-bg` | `#A12C30` / `#FFF0EE` | `#FFB6AE` / `#442528` | Invalid fields and system errors |
| `--focus` | `#2067B0` | `#9BCCFF` | 3px outline, 3px surface-colored offset |

No gradients or blurred surfaces. Warm amber is an uncertainty signal, not the main call to action. Underline body links; do not rely on green alone. Disabled controls use surface-muted, ink-secondary, a visible disabled label/context and no hover styling; no blanket opacity on readable text.

Computed sRGB contrast for specified pairs: light ink/page 13.34:1; secondary/page 5.77:1; white/brand 8.33:1; positive/positive-bg 7.27:1; uncertainty/uncertainty-bg 6.16:1; control-line/white 3.87:1; dark ink/surface 13.58:1; dark secondary/surface 8.71:1; dark button text/fill 10.11:1. Verify all additional combinations and states in implementation; token measurements are not a WCAG conformance certificate.

### Typography, geometry and layering

No new font download is required. Display/editorial headings: `Georgia, "Times New Roman", serif`, weight 400. Form controls, scheme names, labels and paragraphs: `Arial, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`. Use tabular numerals for counts/amounts. System-stack metrics vary; never fix content heights around assumed line counts.

| Role | Desktop size / line height | Mobile | Weight / tracking |
| --- | --- | --- | --- |
| Hero | 56 / 60px | 36 / 40px | serif 400, −0.025em |
| Page/results heading | 40 / 46px | 30 / 36px | serif 400, −0.02em |
| Section heading | 24 / 32px | 22 / 28px | sans 700, −0.015em |
| Scheme name | 22 / 28px | 20 / 26px | sans 700, −0.01em |
| Body, input value | 16 / 24px | same | 400 / 0 |
| Field label, button | 16 / 24px | same | 600 / 0 |
| Supporting text, status | 14 / 20px | same | 400 or 600 / 0 |
| Section eyebrow | 12 / 16px | same | 700 / 0.08em, decorative categorization only |

Spacing tokens: `4, 8, 12, 16, 24, 32, 48, 64, 80, 96px`. Use 8px label-to-input, 8px input-to-help, 24px field-row gaps, 32px section gaps, 64px major-block gaps (40px mobile). Text max-width 65ch, hero copy 46ch. Radius: 4px status strip, 6px controls/buttons, 10px form surface; pills reserved for compact noninteractive tier counters. Result articles are flat, 10px-radius white surfaces with a single 1px border, separated by24px. Internal rule lines distinguish title, evidence and actions; no stacked nested cards or floating shadows.

Borders 1px; status rail 3px. No article shadow. Surface elevation only for open navigation: `0 8px 24px rgba(24,45,37,.10)`; focus offset is not shadow. Layer scale: base0, focus/skip10, optional sticky20, dropdown30; no modal layer is needed. Prefer nonsticky navigation to avoid focus obstruction.

## 3. Layout system and wireframes

Use content width `min(1200px, 100% - 2*gutter)`, centered. At 1440px: 120px side margins, 12 columns with 24px gaps (78px column). At ≥1024px: desktop two-column compositions. At 768–1023px: tablet, eight conceptual columns, 24px gutter, single main content flow; pair form fields where each can stay ≥280px. At ≤767px: mobile, four conceptual columns, 16px gutter and 16px gaps; single-column fields and results. At 320px: 288px usable width, no horizontal page scrolling. At ≥1600px do not stretch beyond 1200px.

### Discovery — `/` initial

```text
[ Checker ]                       [How it works] [About the results]
──────────────────────────────────────────────────────────────────
INDEPENDENT SCHEME DISCOVERY                  01  Tell us about you
Find support.                                02  Understand the match
Know what matters.                     03  Check official details
Short honest introduction; no statistics or mascot.
──────────────────────────────────────────────────────────────────
[280px context rail]    [ remaining width: one form surface         ]
What you will need     [ Your details                              ]
How details are used   [ Describe your situation (optional) ▸      ]
                       [ State                Age                 ]
                       [ Annual household income                   ]
                       [ Community/category   Gender              ]
                       [ More about you (optional) ▸              ]
                       [Find schemes]             [Reset details  ]
──────────────────────────────────────────────────────────────────
Independent service · Source notice · How results work
```

Header height72px desktop and mobile; content aligned to main grid. Header links go to in-page explanatory sections, not nonexistent pages. On mobile keep wordmark and one native `<details>` “Menu” with two 44px-tall anchors; no focus trap. With JS absent the menu and anchors remain usable. Brand navigation goes to GET `/` and clears the current screen; do not hide an unannounced reset behind an icon.

Hero top/bottom64px desktop, 32px mobile. Title maximum two desktop lines; three mobile lines acceptable. Copy: “Explore schemes. Understand the conditions. Take your next step with better information.” Beneath: “Independent guidance. Not an approval service.” Hero eyebrow: “Clarity before you apply.” The right-hand process list is one 402px-wide flat reference sheet with three numbered steps, not three feature cards. On desktop, the sheet balances the two-line editorial headline; no artificial data visualization or metrics appear. On mobile move process explanation below the main form so entry controls arrive sooner.

The description helper is a native disclosure above structured inputs, not a competing primary form. Label “Describe your situation (optional)”. Textarea 120px minimum, max1000 characters, placeholder “For example: I’m 22, studying in Tamil Nadu, with annual household income of ₹2,00,000.” Do not place a real personal narrative in examples. Helper: “We’ll fill the details we can recognize. Check them before searching. Do not include Aadhaar, bank details or contact information.” Action “Fill from description”; keep `form_type=prefill`. After POST, show “Check the filled details” and the actual values. Do not promise comprehensive extraction, answer completeness or automatic scheme search.

### Profile form — same page, not a wizard

Keep all core inputs visible. Show “All five core details are required” plus explicit field labels; community replaces category for Tamil Nadu. Place state first because it determines the category control, then age, income full-width, category/community and gender. Desktop form padding32px; tablet24px; mobile20px. Required notation uses text “(required)” or one explanatory legend plus accessible required state; no large danger badge for normal work.

Use a native `<details>` “More about you (optional)” containing short grouped fieldsets. On first load it is closed; open it on an error inside or when it contains submitted values. Show answered count only from actual submitted values, not inferred defaults. Closing does not clear answers. Unknown/Not sure remains the default; never initialize to No. Keep education visible within the education group regardless of current enrollment: highest completed education can matter for former students.

Submit: “Find schemes”, 48px height, minimum160px width desktop, full width mobile. Reset is a secondary text anchor to GET `/`, “Reset details”; no silent browser persistence. Help copy: “Results are based on the information available. Missing optional details may leave conditions unresolved.”

### Results — same route after valid POST

```text
Checker                                      How results work
Your scheme options
Matches based on your details; confirmation may still be needed.
[Likely eligible: N]   [Possible: M]   anchor links, not score tabs
───────────────────────────────────────────────────────────────
[280px profile rail]  [Likely eligible                         ]
Your details ▾       [Definition + showing 1–20 of N           ]
Edit details         [scheme article → condition → details ▾  ]
                     [Previous       page x of y        Next ]
                     [Possible                               ]
                     [Unknown conditions + showing …         ]
                     [same article pattern                   ]
                     [independent pagination                 ]
                     [aggregate excluded count, explanation  ]
```

Desktop rail280px, gap32px, result column888px at1200 content width. Form/details are initially collapsed behind native details after success; without JS still expandable. Mobile: result heading, counts, “Your details / Edit details” disclosure, then both result sections. Avoid forcing users to scroll the entire original form before results on every POST. Initial entry remains form-first; successful submissions become result-first. Use existing `has_searched`, `gate_message`, `parsed_profile` to choose state, not a new URL/profile query string.

Keep both sections visible with clear headings; no faux tab that hides uncertainty by default. If Likely count is zero, show “No clear matches yet. These schemes need more checking.” Then show Possible immediately. If Possible has zero, omit its empty list but keep zero count with plain text. Never merge categories based on score. Counts use each pagination total, not the number of rendered cards. Show excluded aggregate unobtrusively after the lists: “N schemes did not match one or more checked conditions.” No link to a nonexistent per-scheme rejected view.

Profile rail: definition list, not pill cloud. Default collapsed summary shows “Review or change your details”, not sensitive income/community. Expanded display includes every submitted value; Yes, No and “Not specified” are explicit; rural=false displays “Urban”. Render ₹ with Indian grouping for display; no annual/monthly ambiguity. Do not reconstruct values by parsing reason text. An “Edit details” action opens the form and focuses its heading; users can navigate normally without JS.

### Scheme article and full detail presentation

One Jinja macro serves both outcomes. Use a 1px `--line` border, 10px radius and24px internal padding (20px mobile). No shadow or hover lift. Separate articles by24px; use 1px internal rules rather than a border around every subsection. Desktop top row: status+jurisdiction metadata, then title below. Actions follow content, not squeezed beside long titles. Mobile wraps natural full names without ellipses. Concept card heights are illustrative only: production articles remain content-height, with a minimum of24px between evidence, disclosure and action.

Order:
1. Icon + exact status label: “Likely eligible” in green or “Possible” in amber. Status explanation is visible near each section. Never “Approved”, “Verified”, “Guaranteed” or a percent.
2. Scheme name (h3), ministry/department if present, level/state and type as plain secondary metadata, not six badges.
3. Overview excerpt up to three lines as a visual preview; complete content always in Details. No newly generated benefit summaries. If safe truncation of rendered markdown is unavailable, use full overview and accept taller rows.
4. “What matches your details”: first actual matched reason; disclosure reveals all. If none, “No conditions confirmed yet.” No made-up positive reason or inferred correctness.
5. For either tier, `unknown_reasons` must remain reachable. Possible shows one actual unresolved reason above the fold and “More conditions to check (n)” if needed. Reason strings are not a typed taxonomy: use one honest “Needs checking” list instead of automatically splitting missing answers from policy ambiguity. Visible helper: “Some conditions need more information; others need confirmation from the department.”
6. `<details>` “Scheme details and requirements”: full sanitized overview; benefits; matched list; needs-checking list; documents; application process; source metadata. Expanded content is in document flow, not a modal or invented detail route. At mobile use full width; no nested scroll region. Expand text and chevron once; no animation of huge height.
7. “Official information ↗” link first; “Application / department page ↗” when safe link exists. Identify PDF or external destination using the existing classification. Site type is a destination property, not certification. New-tab text included in accessible name. No “Apply now” promise or fabricated application workflow.
8. “Confirm current conditions with the responsible department.” If date exists: “Catalog review date: [date]”; otherwise omit date and say “Review date not available”. No verified seal; view model lacks a trustworthy human-verification signal.

Inside Details, optional neutral metadata: “Matched facts: n” and “Ranking relevance: High/Medium/Low — a sorting aid, not an eligibility probability.” Do not display raw model score or a confidence chart. Evidence count is not independent policy confirmation. Preserve provided `matched_reasons`, `unknown_reasons` and sanitized markdown rather than generating explanations client-side.

Empty details: “Not listed in the available record. Check the official source.” Unsafe/missing links: omit action, show “Official link unavailable in this record”; never render `href="#"` or an unsanitized fallback.

## 4. Search, filters and pagination

The current product is profile-driven discovery, not a full-text scheme directory. Do not invent a global search box, benefit-range filters, audience shortcuts that set eligibility answers, or “best match” sorting that reorders rule tiers.

Optional frontend enhancement: “Find in these displayed results” filters only the up-to-40 currently rendered articles, matching normalized text in scheme name/ministry/department. Add an All / Likely / Possible local visibility control only if needed after usability testing; it must say “On this page”. Render controls only when JS is available. No network request, new API field, storage or URL updates. Clear button44px. Announce visible count after250ms debounce. Header totals remain the server totals; add “X of Y displayed results visible”. If zero: “No matches on this page. Clear this filter or check another page.” Never report global zero results. Filters reset on POST page navigation, with that limitation stated. No claims of catalog-wide filtering.

Pagination remains CSRF-protected POST using existing hidden fields, preserving the other tier’s page counter. Label nav “Likely eligible pages” / “Possible pages”; 44px minimum Previous/Next controls, “Page x of y · items a–b of n”. Desktop at each section footer; mobile previous/count/next wrapping to two rows below360px. Disabled buttons are actual disabled controls or plain text, not clickable empty anchors. No infinite scroll or one shared page index. On enhanced navigation focus the corresponding section heading after render; do not append sensitive state to the fragment, URL or history.

## 5. Field contract and progressive disclosure

Use existing transport names and allowed values. Exact option labels may improve readability but posted values remain identical. No automatic answers based on a selected persona or age. No uploads or collection of identifiers.

| Field(s) | UI control / copy | Requirement and transport |
| --- | --- | --- |
| `state` | Native select, “State or Union Territory of domicile” | Core required; use `all_states`, no new options. Put before community. |
| `age` | Number, “Age in completed years”, inputmode numeric | Preserve existing HTML min1/max120; route/API accept0, an existing discrepancy to resolve separately before changing the UI contract. |
| `income` | Text with numeric inputmode, “Annual household income (INR)” | Core required; accepts nonnegative whole INR up to100,000,000 on server, comma separators allowed. Help “For a year, not a month. For example 2,00,000.” Do not auto-convert monthly or lakh expressions in this field. |
| `category` / `community` | Native select, “Reservation category” / “Community (Tamil Nadu)” | Core conditional; server-provided TN options. Keep mapping on server. On state change reveal the applicable field, announce it, clear only now-inapplicable category/community as current JS does. No silent guessed category. |
| `gender` | Native select, current Female/Male/Other values | Core required; do not invent category-specific exclusions in frontend. |
| `student`, `education_level` | “Currently enrolled as a student?”; “Current or highest education level” | Optional; Yes/No/Not sure (empty). Education group visible when expanded even for No/Unknown. Keep current option constants and age/education validation. |
| `disability` | “Do you have a disability of 40% or more?” | Optional Yes/No/Not sure. Help: “Some schemes require a different threshold or documentation; this answer may not resolve every condition.” No precise percentage input: unsupported here. |
| `bpl`, `minority` | “Below Poverty Line (BPL) status?”; “Minority community status?” | Optional; never infer from income, name or religion. Say use known status; otherwise Not sure. |
| `widow`, `farmer` | “Widow or destitute status?”; “Farmer or agricultural worker?” | Preserve combined backend meanings; explain yes indicates at least one listed situation. Do not split into independent answers without contract changes. |
| `senior_citizen` | “Senior citizen status (60+)?” | Optional, secondary group. Do not preselect from age; backend handles facts. Avoid suggesting it adds independent evidence to age. |
| `rural` | “Area of residence”, native select: Not specified / Rural / Urban | Preserve current accepted form values, not yes/no visual labels. |
| `academic_percentage` | “Qualifying marks (%)”, decimal0–100 | **API/model supported, HTML integration blocked**. Future education subsection; blank remains Unknown. |
| `cgpa`, `cgpa_scale` | Two adjacent labeled numeric inputs “CGPA” / “Out of” | **Blocked on HTML integration**; cgpa0–10, scale>0–10, score≤scale; never assume10 or convert to percentage. Both may coexist with marks; never assume an OR path. |
| `land_size`, `land_unit` | “Land area” decimal0–100,000 + native Acres/Hectares | **Blocked on HTML integration**; unit required with area. No bigha conversion or ownership-category inference. |
| `residency_years` | “Years of continuous residence in this state”, decimal0–120 | **Blocked on HTML integration**; do not infer from age or selected state. |

Optional groups, all in one disclosure: Education (student, level); Household/status (BPL, minority, widow, disability); Work/residence (farmer, rural, senior). A later integrated advanced subsection places academic values under Education, landholding under Work, residency under Residence. Education and land details must be reachable even without student/farmer=Yes, since those answers are not universal prerequisites. Expanded fields are never hidden merely because a short persona label was selected.

**Release boundary:** Phase5 frontend-only work may restyle/reorganize existing controls. Do not render enabled extended-field controls yet: POST `/`, prefill mapping, `form_data`, confirmation summary and pagination currently discard them. Follow-up backend approval must cover all five paths and exact validation before exposing these already-supported model/API capabilities. Avoid bypassing HTML CSRF through the exempt JSON endpoint. Extended fields in concepts/specification are design-ready but explicitly not shipping under a frontend-only change.

## 6. States and interaction rules

| State | Content/action | Focus and accessibility behavior |
| --- | --- | --- |
| Initial | Hero + core form; helper/optional sections closed | No autofocus; first Tab reaches Skip to main. |
| Description parsed | “Check the filled details” and actual values; missing fields remain blank | Focus confirmation heading; never claim the profile is verified. |
| Incomplete/invalid | Summary “Check the highlighted details”; concise field error and correction | Show summary before form, link errors to inputs. `aria-invalid=true`, `aria-describedby` joins help+error. Generic server gate retained when precise mapping is unavailable; do not parse human prose into guessed field errors. |
| Submit | Prefill: “Reading your description…”; search: “Checking scheme conditions…”; pagination: “Loading this page…” | Disable only initiating submit after validation. Keep input values; one polite status region. Restore on pageshow/back navigation and failure. Do not disable fields needed in POST. |
| Slow request | After800ms show static 2–3-row skeleton only for an enhanced in-place request; original POST keeps compact status | Skeleton `aria-hidden`, container `aria-busy`. No fake percentage/time estimate. No artificial delay or fabricated results. |
| Success | Counts + separate tiers + editable profile | On page load with results, JS focus results heading `tabindex=-1`; no-JS title/heading communicates result state. |
| Only Possible | “These schemes need more checking” | Keep missing/uncertain reasons visible, amber, text + icon. |
| No retained schemes | Honest limitation copy; “Check your details” opens form | Never suggest changing true income or identity to qualify. No unfounded statutory certainty. |
| No local filter matches | Explicitly “on this page”; Clear filter | Live count politely; keyboard focus stays in filter. |
| No network / interrupted enhanced request | “We couldn’t load results. Your on-screen details are unchanged.” Retry button only if state actually remains in DOM | Do not claim preservation after a full navigation to an error page. No background retry storm. |

Button states: default forest, hover dark-forest, active darker; no geometric movement. Text link underline on default, 2px underline hover. Field hover border brand; focus ring always visible; error border danger with text/icon. Native select rather than custom combobox unless native usability is proven inadequate. All state changes retain adequate contrast in both themes.

Motion: 120ms color/opacity, 180ms small disclosure icon rotation, easing `cubic-bezier(.2,0,0,1)`. No parallax, bounce, card translation, looping shimmer or auto-scroll on every keystroke. Under `prefers-reduced-motion: reduce`, transitions none and scroll behavior auto. Opening details is instantaneous; no layout height animation. Skeletons are static even without reduced-motion.

### Error page family

Same Checker header and page background, narrow640px content, top spacing80px desktop/40px mobile. Small neutral code, serif h1, plain body and one main recovery action; do not make a large yellow status code the main content. `<main>` with one h1 and useful document title.

- 400 input: “We couldn’t read that request.” Explain checking input and returning to form.
- CSRF400: “Please reopen the form.” Explain security verification expired; GET `/` action gets a fresh token. Do not resubmit automatically or remove CSRF.
- 404: “This page isn’t here.” “Go to Checker”.
- 413: “That description is too long.” Direct to shorter text; visible textarea limit stays1000. Do not disclose raw submitted text.
- 429: “Please wait before trying again.” Honor actual retry headers if supplied; otherwise “Try again shortly”, no invented countdown.
- 500: “We couldn’t complete the check.” Provide GET `/` recovery; do not promise “the engineering team has been notified” without a verified mechanism.

The current route supplies fixed error messages: bespoke new copy beyond mapping by error code/title requires a later coordinated handler/template edit. In this design-only phase it is specification, not a changed service behavior.

Footer: top border, 32px padding, two columns desktop/stack mobile. “Checker · Independent scheme discovery.” Source/snapshot text only from available context. “Confirm current requirements with the official department.” In-page How results work and privacy explanation; no dead Privacy/Terms/account links. Explain that details are submitted to check conditions and not placed in pagination URLs; do not promise anonymous analytics, deletion schedules or storage policies not implemented.

## 7. Accessibility and responsive acceptance

Target WCAG2.2 AA. These requirements guide implementation; this document does not certify the application. [Contrast guidance](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html): normal text≥4.5:1, large text≥3:1. Essential control boundaries/icons and states≥3:1 against adjacent surfaces. Do not use the decorative `--line` as an input boundary.

- Product standard: interactive targets≥44×44 CSSpx with8px separation where practical. WCAG2.2 AA's [minimum target criterion](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) is24×24 with exceptions; do not incorrectly describe44px as the AA minimum.
- Semantic `<header>`, `<nav>`, `<main id=main-content>`, sections with headings and `<footer>`. One h1 per state; h2 tier headings; h3 scheme names. DOM order equals visual/keyboard order. No positive tabindex.
- Every label associated; fieldset/legend for related questions; errors not color-only. Native details retain keyboard interaction and visible marker. Decorative SVG icons `aria-hidden`; no emoji as the sole status signal.
- Focus ring3px+3px offset; no clipping at overflow containers. [Focus-not-obscured guidance](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html): focused controls cannot be entirely covered. Product target is fully visible focus, so avoid sticky mobile bottom actions and modal drawers.
- At200% text zoom and400% browser zoom/reflow, no lost controls or content; long ministry names, expanded tables/markdown and source URLs wrap with `overflow-wrap:anywhere`. Tables in scheme source material get labeled local horizontal scrolling only when unavoidable.
- Link purpose identifies the scheme and destination/new tab. External-link icons do not substitute for text. “High relevance” explanations remain visible or keyboard-discoverable, not hover-only tooltip content.
- Test keyboard-only, VoiceOver/Safari and NVDA/Firefox during implementation. Test no-JS form submission, optional disclosures, Possible visibility and both pagers. Test Windows forced colors and native control focus.
- Test widths320,390,768,1024,1440 and1920px. At tablet flatten sidebar above results, preserve 2-column core form where width permits. Mobile actions stack and summaries wrap; no horizontal card carousel.

### Light/dark strategy

Ship light as the reference theme; define both token sets now. Dark is a token substitution via `prefers-color-scheme` after full dark-state review. No new preference persistence or toggle is necessary for first release. If a toggle is later added, only theme choice may be stored, never profile fields. Set appropriate `color-scheme` for native controls. Do not invert photos/icons globally. Recheck every semantic badge, input, error and focus pair before enabling dark by default. Desktop and mobile dark concepts now demonstrate token substitution; full dark accessibility acceptance remains an implementation gate.

## 8. Engineering roadmap and boundaries

No production changes are part of this deliverable. Implementation stays Flask/Jinja with the current self-hosted assets and no new framework or dependency requirement.

| Sequence | Intended files | Work and completion gate |
| --- | --- | --- |
| 1. Foundation | `static/css/style.css`; future `templates/base.html` | Semantic tokens, grid, typography, shared shell/error layout. Bootstrap may remain underneath but custom components own final appearance; avoid specificity battles. Verify contrast and320px layout. |
| 2. Form | `templates/index.html`; `static/js/main.js` | Reorder current fields, native disclosures, truthful prefill copy, explicit Unknown, full profile definition list. Preserve name/id/value contracts, CSRF and server gate. Verify yes/no/blank round trips and TN toggling. |
| 3. Results | Future Jinja result macro; `index.html` | Shared article, full detail disclosure for both tiers, provenance caveat, visible Possible section, dual POST pagers. Compare rendered IDs/counts/order to backend before/after. |
| 4. Feedback | `main.js`, error template | Validation enhancement, differentiated pending labels, focus restoration, reduced motion, conditional visible-page filtering. Native POST remains available. No new API adapter solely for design. |
| 5. Optional cleanup | CSS/JS/vendor references | Remove unused tab/chart hooks only after verifying no rendered use. Never remove scoring fallback. No percentage visualization. |
| 6. Separately approved integration | HTML POST handler, prefill, view model and pagination | Extended academic/land/residency fields and error mapping. Pair validation and complete round-trip checks required before controls ship. API schema unchanged. Not authorized/implemented in this design task. |
| 7. QA and dark | Targeted frontend/route tests, styles | Visual reference comparison, assistive-tech checks, device/zoom checks, privacy/security regression checks; only then enable dark palette. |

CSP remains self-only for styles/scripts/fonts: no CDN fonts, inline handlers/styles, remote analytics or new unsafe-inline. Use external static JS/CSS; retain nonce use where required. Use Jinja autoescape, `safe_markdown`, `safe_url` and current external-link safety attributes. Never rebuild scheme HTML from unsanitized `innerHTML`. No profiles in URL, local/session storage, browser analytics payloads or debug logs. Do not cache recommendation responses or add a service worker. POST hidden fields necessarily exist in page source; do not claim otherwise.

### Measurable definition of done for later implementation

1. Initial, prefilled, invalid, Likely-only, Possible-only, mixed, zero-match and each error family have approved desktop/mobile references; same heading order and tokens throughout.
2. All text/control contrast requirements pass automated calculations; no status is communicated solely by color. No critical accessibility violations in automated checks, plus completed manual keyboard/screen-reader paths.
3. Every interactive control meets the44px product target. No page overflow at320px,200% text zoom or400% reflow; full scheme names and reasons remain accessible.
4. POST field values, selected TN community mapping, No/Unknown handling, eligibility tiers, scheme order and counts remain identical for the same test inputs. Model unavailable mode still serves the same heuristic-backed behavior.
5. Twenty-item-per-tier HTML pagination preserves both page indexes and all supported profile fields. No sensitive values appear in URL/history or referrer; browser devtools confirms no new external requests/storage.
6. With JavaScript disabled, core search, CSRF submission, optional fields, full scheme details, Possible results and pagination remain functional. Filter enhancement is absent, not broken.
7. Long-case QA:180-character scheme title,1,000-word source detail,10 unresolved reasons, zero matched reasons, missing dates/documents/links. No fixed-height truncation prevents reading requirements.
8. Existing local assets only; no added third-party network payload. No animation-induced layout shift; use CLS≤0.1 and p75 LCP≤2.5s as measured performance targets, not claims about today's application. Rule-evaluation/server latency is separately measured, not hidden with a skeleton.
9. Run formative tasks with at least five representative participants when available: enter accurate profile; distinguish Possible from approval; locate one unresolved condition; find official source; edit and paginate. Target≥4/5 completing each without assistance; any “Possible means approved” misunderstanding blocks release. This is a planned study, not completed evidence.
10. Extended fields stay out of the released form until integration gate6 passes. No account system, new application workflow, verified badge, global search, language switch or ML activation is implied by the redesign.

## Design validation performed in this step

Source audit and token contrast arithmetic only; SVG concepts are illustrative. No production files, backend, datasets or ML settings changed; no dependencies installed, tests run, commits or pushes. Visual concepts require production-browser and assistive-technology QA after implementation; source review cannot prove mobile usability or WCAG conformance.


## Phase 5.3A refinement — design decision and additional states

This refinement retains the completed audit and interaction contracts above. It changes the design artifacts only. The refined direction is **forest editorial**: recognisable document geometry in the logo, quieter warm-paper space, crisp sans-serif controls, serif display headlines, and explicit condition explanations. Modern software polish comes from optical alignment, consistent controls, clear state transitions and cohesive light/dark surfaces—not an AI dashboard, gradient, metrics wall or animated decoration.

### Palette decision

[Side-by-side palette study](design/palette-comparison.svg) holds typography, content and geometry constant. Forest uses brand `#155848`, warm paper `#F6F5EF` and ink `#182D25`. The navy alternative uses brand `#173B63`, the same paper and white surfaces, and would use ink `#16283D`. Navy is credible and gives stronger semantic separation from positive green, but reads closer to conventional B2B/government software. Forest has more continuity and distinction with the editorial typography. **Choose forest**; do not blend navy into an additional brand accent. The existing blue remains a focus-only accessibility token. This is an editorial design judgment, not user-research evidence.

Guard against green implying approval: brand buttons contain action verbs; Likely labels always contain explicit status text and an explanation. Possible uses amber plus an information icon, stays equally discoverable and is never hidden as a lesser result. A source link carries an external-link icon, never a verification shield.

### Geometry and reliable icon system

All SVG concepts use vector linework for arrows, chevrons, check symbols, information symbols, magnifiers and menu controls. No Unicode arrows, icon-font glyphs or emoji render the icons. Icons occupy a16px drawing area within a20px optical box; primary controls reserve44px hit targets in implementation. Stroke2px, round caps/joins; information-circle stroke1.5px. Buttons48px high with16px horizontal padding and a trailing16px vector arrow. The static SVG is not itself an interactive accessible control. Production icons remain hidden from assistive technology when adjacent text supplies their meaning.

The top bar is72px in both desktop and mobile reference compositions; retain that height for implementation consistency. The form and cards share10px outer radii,6px input/button radii,4px status backgrounds. Only the logo uses8px. Section names and form labels use Arial Bold700 to match the available mockup typeface; Georgia400 remains display-only. System fonts are not embedded, so exact line breaks need cross-platform browser verification.

### Refined scheme-card hierarchy

Read order is status → scheme title → jurisdiction/source metadata → evidence or unresolved condition → details disclosure → official source. Status is14px, scheme title22px desktop/20px mobile, body16px and secondary evidence14px. The example names and evidence are fictional and explicitly labeled in every results composition. The action row is left-aligned to the text grid and uses outlined source buttons so the main “Find schemes” action remains visually distinct. Cards are not clickable surfaces. The green matched-condition line never substitutes for unresolved details; the amber information band stays visible on Possible cards.

Header tier indicators identify both result classes; numerical totals live in section headings/“Showing” metadata. Mockups show a one-item sample per class, so no pagination controls are fabricated. Real counts and the two POST pagers retain the original specification. Do not display a pager for a one-page tier.

### Artifact inventory and state coverage

| Concept | Exact canvas | Design intent |
| --- | --- | --- |
| [Desktop discovery](design/desktop-discovery.svg) | 1440×1220 | Refined logo, new hero copy, single process sheet, core form |
| [Mobile discovery](design/mobile-discovery.svg) | 390×1420 | Compact editorial headline, sequential core fields, full-width action |
| [Desktop results](design/desktop-results.svg) | 1440×1240 | Profile rail, balanced article surfaces, separated uncertainty |
| [Mobile results](design/mobile-results.svg) | 390×1450 | Wrapped hierarchy, in-flow actions, visible Possible section |
| [Desktop dark](design/desktop-dark.svg) | 1440×1240 | Identical results structure in dark semantic tokens |
| [Mobile dark](design/mobile-dark.svg) | 390×1450 | Dark controls, status contrast and text rhythm |
| [Expanded form](design/desktop-expanded-form.svg) | 1440×1300 | Optional groups; explicit No, Urban and Not sure; no guessed defaults |
| [Scheme details](design/desktop-scheme-details.svg) | 1440×1240 | In-flow expanded source/detail reading, uncertainty, missing metadata |
| [Validation error](design/mobile-validation-error.svg) | 390×1240 | Two missing values, error summary, retained fictional answers |
| [Empty results](design/mobile-empty-results.svg) | 390×1030 | Honest limitation, accurate-detail recovery, no suggestion to alter truth |
| [Palette comparison](design/palette-comparison.svg) | 1440×650 | Forest versus navy with matched composition |

Optional-form example values are presentation fixtures, not defaults. The expanded-form composition contains only controls already supported by the HTML flow. Academic scores, land units and residency durations remain subject to the explicit backend-integration boundary in §5. No new input silently bypasses CSRF via the JSON API.

Details are an expansion of the existing result article, not a new route or popup. Desktop uses696px reading content and400px source context separated by40px; on mobile they stack in that order, with20px padding and24px section gaps. Missing documents/source dates receive honest text, not invented facts. New-tab actions retain destination classification and sanitization requirements.

Validation example has only age and income missing; other required sample fields are filled. Summary links should focus those fields during implementation, preserve values and expose `aria-invalid` and described errors. Empty results use “No matches yet”, followed by the actual limitation and “Check your details”; no certainty claim, auto-adjustment, fake support channel or new backend feature.

### Delivery boundaries

All original privacy, no-storage, CSRF, sanitization, reduced-motion, no-JS and rule-authority requirements remain binding. No experimental model activation, eligibility-confidence percentage, verified badge or real-world outcome claim is introduced. Dark mode and these states are **design concepts**, not implemented interfaces. Desktop/tablet/mobile production QA, zoom/reflow, assistive-technology checks, font rendering and participant evaluation remain outstanding. No tests, dependency installations, production edits, commits or pushes are part of Phase5.3A.

The small [SVG generator](design/generate_concepts.py) is design-authoring source, not application code; it uses only Python's standard library and writes SVGs beside itself. It makes logo/icon geometry and repeated components consistent across the concepts.

Visual review: [all concepts at a glance](design/concept-review.png). This contact sheet was rendered from the SVG primitives using existing local imaging tools and inspected for composition and text fit. It is a review aid, not a browser screenshot or accessibility test. No test suites were run. Browser font rendering, responsive behavior and assistive-technology verification remain outstanding.
