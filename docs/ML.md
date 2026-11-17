# Machine Learning System & Evaluation Documentation

## 1. System Role & Philosophy

In public governance and civic technology, **eligibility is a legal determination**, not a statistical guess. A machine learning model that acts as a black-box gatekeeper risks violating statutory entitlement criteria and producing hallucinations.

Therefore, this architecture strictly decouples:
1. **The Rule Engine (Source of Truth)**: Evaluates deterministic statutory criteria (age bounds, income limits, quota categories, student requirements). If a citizen violates an explicit statutory threshold, they are strictly ineligible.
2. **The ML Model (Match Confidence & Ranking)**: Predicts a calibrated continuous relevance score ($0.0\% - 100.0\%$) for each scheme. This determines the visual order and priority ranking of eligible schemes, prioritizing candidates with greater socio-economic need and quota relevance.

```
Citizen Query ──► NLP Entity Parser ──► UserProfile
                                             │
                    ┌────────────────────────┴────────────────────────┐
                    ▼                                                 ▼
        [Deterministic Rule Engine]                       [Statistical ML Ranker]
       Evaluates statutory criteria                       Computes continuous fit
       (Age, Income, Quota, Domicile)                     score P(match | features)
                    │                                                 │
                    └────────────────────────┬────────────────────────┘
                                             ▼
                             Ranked & Explainable Recommendations
```

---

## 2. Synthetic Dataset Generation & Disclaimer

> [!IMPORTANT]
> **Synthetic Data Statement:** No actual citizen Personally Identifiable Information (PII) was collected or processed. All training samples were procedurally synthesized to reflect realistic Indian demographic distributions across age, income, reservation categories, genders, and states.

### Sampling Distribution
- **Population**: $N = 4,000$ paired interactions generated across $160$ synthetic citizen profiles evaluated against $25$ real central government schemes.
- **Demographics**:
  - **Age**: Mixed distribution covering students (15–25, 40%), working adults (26–50, 45%), and seniors (51–75, 15%).
  - **Income**: Weighted towards lower socio-economic tiers: Low ($< ₹2.2L$, 40%), Lower-Middle ($₹2.2L - ₹4.5L$, 35%), Middle ($₹4.5L - ₹9L$, 20%), High ($> ₹9L$, 5%).
  - **Reservation Categories**: General (35%), OBC (30%), SC (15%), ST (8%), EWS (7%), Minority (5%).
- **Controlled Noise**: A $5\%$ random label-flipping rate was introduced during synthesis to simulate administrative realities (e.g. documentation discrepancies, discretionary grants, or quota exhaustion).

---

## 3. Feature Engineering & Label Leakage Prevention

A common anti-pattern in junior ML projects is **label leakage**—feeding features into the model that directly encode the ground-truth eligibility outcome (e.g., boolean flags like `is_age_valid` or `all_rules_passed`).

To ensure statistical validity, our model uses **continuous and normalized distance metrics** rather than binary outcome flags:

| Feature Name | Type | Description | Leakage Defense |
| :--- | :--- | :--- | :--- |
| `age_norm` | Continuous | $\text{user.age} / 100$ | Raw normalized age; does not indicate if age is valid. |
| `age_to_min_diff` | Continuous | $(\text{user.age} - \text{scheme.min\_age}) / 50$ | Relative margin to minimum age threshold. |
| `age_to_max_diff` | Continuous | $(\text{scheme.max\_age} - \text{user.age}) / 50$ | Relative margin to maximum age ceiling. |
| `income_ratio` | Continuous | $\text{user.income} / \text{scheme.max\_income}$ | Normalized consumption ratio (clamped to $[0.0, 3.0]$). |
| `income_headroom_norm` | Continuous | $\max(0, \text{scheme.max\_income} - \text{income}) / 500\text{k}$ | Financial need headroom; higher values reflect greater need. |
| `category_targeted` | Categorical | $1.0$ if targeted quota, $0.5$ if open/ALL, $0.0$ if mismatch | Representation of demographic priority alignment. |
| `student_required` | Binary | $1.0$ if scheme requires student, else $0.0$ | Scheme attribute only. |
| `user_is_student` | Binary | $1.0$ if applicant is student, else $0.0$ | Citizen attribute only. |
| `gender_match` | Categorical | $1.0$ if gender matches scheme, else $0.0$ | Representation of gender alignment. |
| `state_match` | Categorical | $1.0$ if state matches domicile, else $0.0$ | Domicile coverage indicator. |

---

## 4. Quantitative Evaluation & Benchmark Results

The dataset was evaluated using a **stratified $80/20$ train-test split** ($3,200$ training rows, $800$ held-out test rows) with a `StandardScaler + LogisticRegression` pipeline.

### Performance Summary
- **Accuracy**: $80.00\%$
- **Precision**: $69.88\%$
- **Recall**: $89.23\%$
- **F1-Score**: $78.38\%$
- **ROC-AUC**: $0.8712$

### Confusion Matrix (800 Held-Out Test Samples)

| | Predicted Ineligible (0) | Predicted Match (1) |
| :--- | :---: | :---: |
| **Actual Ineligible (0)** | **350** (True Negative) | **125** (False Positive) |
| **Actual Match (1)** | **35** (False Negative) | **290** (True Positive) |

> [!NOTE]
> **Recall Optimization ($89.23\%$):** In citizen welfare recommendations, false negatives (failing to present a scheme for which a citizen qualifies) are significantly more detrimental than false positives. The high recall guarantees that qualified citizens are rarely overlooked.

---

## 5. Production Lifecycle & Serialization

1. **Joblib Serialization**: The trained Scikit-Learn `Pipeline` is serialized to `ml/model.joblib`.
2. **Metadata Versioning**: A lightweight manifest (`ml/model_metadata.json`) records model version, training timestamps, hyperparameters, and test metrics for auditable provenance.
3. **Startup Loading with Heuristic Fallback**:
   - `SchemeScorer` loads the model **once at application startup**.
   - If `model.joblib` is missing, corrupted, or incompatible, the service automatically falls back to an explainable deterministic heuristic without throwing runtime 500 errors.
4. **Per-Scheme Execution**:
   - Scores are computed once per scheme (`score(user, scheme)`), ensuring $O(N)$ efficiency where $N$ is the catalog size.

---

## 6. Interview Defense Guide

### Q1: *"Why not let the ML model decide eligibility directly?"*
**Answer**: In government and legal domains, eligibility is governed by constitutional and statutory mandates. A classifier produces probabilities ($P \in [0, 1]$), which can hallucinate or introduce bias. The deterministic Rule Engine ensures $100\%$ legal compliance and explainability (`failed_reasons`), while the ML model is reserved for ranking schemes by user relevance and need.

### Q2: *"Why did you use synthetic data instead of real application logs?"*
**Answer**: Real welfare application datasets contain sensitive PII (Aadhaar, income certificates, caste records) and are not publicly accessible due to Indian data privacy laws. Synthetic data generated from published government guidelines allows simulating edge-case demographics without historical collection bias.

### Q3: *"How did you prevent label leakage?"*
**Answer**: Features were restricted to continuous distances, ratios, and independent attributes (e.g. `income_ratio`, `age_to_min_diff`) rather than boolean outcome flags. The model learns decision boundaries across multi-dimensional criteria rather than echoing rule engine outputs.

