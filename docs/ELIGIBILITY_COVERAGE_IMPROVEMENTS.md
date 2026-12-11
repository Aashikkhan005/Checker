# Eligibility Coverage Improvements (Step 4.8C)

## 1. Previous Limitations

The catalog audit ([DATA_QUALITY_AUDIT.md](file:///Users/aashikkhan/Desktop/checker/docs/DATA_QUALITY_AUDIT.md)) identified 1,001 records mentioning criteria cues outside the existing 16 structured rules (such as academic marks/CGPA, landholding sizes, and residency duration) and 289 records with `has_parsed_rule=false` whose text contained age, income, or category requirements. Because those criteria were not evaluated, applicants could receive `Likely eligible` on schemes with unverified mandatory academic, land, or residency conditions.

## 2. Implemented Capabilities & Safety Fixes

- **Extended Profile & API Contract ([models.py](file:///Users/aashikkhan/Desktop/checker/app/models.py), [schemas.py](file:///Users/aashikkhan/Desktop/checker/app/schemas.py), [routes.py](file:///Users/aashikkhan/Desktop/checker/app/routes.py)):**
  - Added optional fields defaulting to `None`: `academic_percentage`, `cgpa`, `cgpa_scale`, `land_size`, `land_unit` (`acres` / `hectares`), and `residency_years`.
  - Enforced finite float validation (`allow_inf_nan=False` / `math.isfinite`) and paired constraints (`cgpa` requires `cgpa_scale` and `cgpa <= cgpa_scale`; `land_size` requires explicit `land_unit` in `acres`/`hectares`).
- **Conservative Free-Text Extraction ([parser.py](file:///Users/aashikkhan/Desktop/checker/app/services/parser.py)):**
  - Added `parse_academic_percentage`, `parse_cgpa`, `parse_landholding`, and `parse_residency_years` (supporting `"for more than N years"`, explicit units, and explicit CGPA scales without guessing).
- **Conservative Rule Evaluators ([eligibility.py](file:///Users/aashikkhan/Desktop/checker/app/services/eligibility.py)):**
  - `AcademicCriteriaRule`: Requires genuine academic context per `%` match (without discarding mandatory marks when disability/subsidy/optional wording appears in a separate clause on the same line), preserves exclusive operators in both CGPA regex branches (`"CGPA more than 7 out of 10"`), distinguishes explicit `AND` from `OR` pathways (including multiline `Or ...` bullets) rather than defaulting ambiguous relationships to `AND`, and routes multi-stage, upper-bound, negated, category-relaxed, or unscaled CGPA requirements to `unknown` (`Possible`).
  - `LandholdingRule`: Masks negated upper bounds (`"not more than 2 acres"`) before matching lower bounds, evaluates clauses independently so benefit/optional notes do not suppress mandatory land bounds on the same line, collects all lower/upper bounds without silent overwriting, detects unsupported local units (`bigha`, `katha`, `kanal`, `guntha`, `marla`, `cent`), and converts `hectares` to `acres` (`1 ha = 2.47105 acres`).
  - `ResidencyDurationRule`: Handles `"for more than"`, `"for at least"`, `"for the last/past"`, preserves inclusive vs. exclusive bounds, distinguishes family-member residency (`parents`/`father`/`mother`/`spouse`) and multi-duration rules (`unknown`), and preserves `"native/born ... or ... N years"` OR-pathways.

## 3. Before-and-After Coverage Measurements

Measured across the 4,698-scheme catalog ([schemes.json](file:///Users/aashikkhan/Desktop/checker/data/schemes.json)):

- **Academic criteria:** **211** schemes detected (**107** unambiguous; 104 conservatively flagged ambiguous/multi-stage/category-relaxed/unscaled as `unknown`).
- **Landholding bounds:** **100** schemes detected (**48** unambiguous; 52 conservatively flagged multi-threshold/category-specific/unsupported unit as `unknown`).
- **Residency duration:** **69** schemes detected (**67** unambiguous; 2 flagged family-member/multi-duration as `unknown`).

Reproducible profile shifts (`(Likely eligible, Possible, Not eligible)`):

| Profile | Before (16 rules) | After (19 rules) | Effect |
| --- | --- | --- | --- |
| `22y TN OBC student` (no extended fields) | `(59, 681, 3958)` | `(52, 688, 3958)` | 7 schemes moved `Likely` -> `Possible` (missing marks/residency) |
| `22y MH SC student` (no extended fields) | `(59, 594, 4045)` | `(53, 600, 4045)` | 6 schemes moved `Likely` -> `Possible` |
| `40y Farmer 2 acres, 10y residency` | `(15, 546, 4137)` | `(12, 549, 4137)` | 3 schemes moved `Likely` -> `Possible` |
| `20y Student 85%, 8.5/10 CGPA, 10y` | `(58, 545, 4095)` | `(54, 549, 4095)` | 4 ambiguous/multi-stage academic schemes safely moved `Likely` -> `Possible` |

## 4. Remaining Limitations & Risks

- **ML/Scoring untouched:** `app/services/scoring.py` and `FEATURE_VERSION = "2.0"` heuristic fallback were preserved unchanged.
- **Remaining unsupported criteria:** Complex subject/stream prerequisites, institution accreditation, multi-year business turnover, family-member employment rules, local land units (`bigha`/`cent`), and unscaled CGPA rules remain `Possible` for manual confirmation on `myscheme.gov.in`.
- **No ground-truth accuracy claim:** Coverage measurements reflect rule-extraction counts and conservative `Possible` gating, not independent real-world eligibility accuracy.
