# Public REST API Documentation

The Government Scheme Finder provides a stateless, authenticated JSON REST API for civic technology integrators, mobile applications, and third-party portal integrations.

---

## Base URL
```
http://127.0.0.1:5000/api
```

---

## 1. Scheme Recommendations Endpoint

### `POST /api/recommend`
Evaluates a citizen's profile against all 25 central government schemes using the deterministic rule engine and scores qualified schemes using the statistical ML priority ranker.

- **Authentication**: None (Public Endpoint).
- **CSRF Protection**: Exempted for programmatic clients.
- **Content-Type**: `application/json`

### Request Payloads

You can submit **either** a natural language query string **or** structured demographic parameters:

#### Option A: Natural Language Query (NLP)
```json
{
  "query": "I am a 22-year-old female student from Maharashtra, family income 2.5 lakh, OBC category"
}
```

#### Option B: Structured Demographic Parameters
```json
{
  "age": 22,
  "income": 250000,
  "category": "OBC",
  "student": true,
  "gender": "FEMALE",
  "state": "Maharashtra"
}
```

### Request Fields Specification

| Field | Type | Required | Constraints | Description |
| :--- | :--- | :---: | :--- | :--- |
| `query` | string | Optional | Max 1000 chars | Freeform citizen description in English. |
| `age` | integer | Optional | $0 \le \text{age} \le 120$ | Applicant age in years. |
| `income` | integer | Optional | $0 \le \text{income} \le 100,000,000$ | Annual household income in Indian Rupees. |
| `category` | string | Optional | Max 50 chars | `GENERAL`, `OBC`, `SC`, `ST`, `EWS`, or `MINORITY`. |
| `student` | boolean | Optional | `true` or `false` | Whether currently an enrolled student. |
| `gender` | string | Optional | `FEMALE`, `MALE`, `OTHER`, `ALL` | Candidate gender. |
| `state` | string | Optional | Max 50 chars | Indian State or Union Territory. |

---

### Successful Response Example (`200 OK`)

```json
{
  "status": "success",
  "citizen_profile": {
    "age": 22,
    "income": 250000,
    "category": "OBC",
    "student": true,
    "gender": "FEMALE",
    "state": "Maharashtra"
  },
  "missing_fields": [],
  "total_eligible": 4,
  "total_ineligible": 21,
  "eligible_schemes": [
    {
      "name": "Post Matric Scholarship for OBC Students",
      "type": "Student Scholarship",
      "score": 85.3,
      "description": "Financial assistance for Other Backward Classes students pursuing post-matriculation courses across universities and colleges.",
      "official_url": "https://socialjustice.gov.in",
      "required_documents": [
        "OBC-NCL Certificate",
        "Income Certificate",
        "Aadhaar Card",
        "Admission Receipt"
      ],
      "matched_criteria": [
        "Age 22 satisfies age requirement (15 to 30 years)",
        "Income ₹250,000 is within ceiling of ₹250,000",
        "Category 'OBC' qualifies for scheme reservation",
        "Enrolled student status verified",
        "Open to all genders",
        "Applicable across all Indian States & UTs"
      ]
    },
    {
      "name": "Central Sector Scheme of Scholarship for College and University Students (PM-USP)",
      "type": "Student Scholarship",
      "score": 81.2,
      "description": "Financial assistance from Department of Higher Education for meritorious students scoring above 80th percentile in Class 12 pursuing regular degree courses.",
      "official_url": "https://scholarships.gov.in",
      "required_documents": [
        "12th Marksheet",
        "Aadhaar Card",
        "Income Certificate",
        "College Admission Proof"
      ],
      "matched_criteria": [
        "Age 22 satisfies age requirement (17 to 25 years)",
        "Income ₹250,000 is within ceiling of ₹450,000",
        "Open to all demographic categories",
        "Enrolled student status verified",
        "Open to all genders",
        "Applicable across all Indian States & UTs"
      ]
    }
  ],
  "ineligible_schemes": [
    {
      "name": "Begum Hazrat Mahal National Scholarship",
      "type": "Student Scholarship",
      "official_url": "https://bhmnsma.gov.in",
      "disqualification_reasons": [
        "Age 22 exceeds maximum limit of 20 years",
        "Income ₹250,000 exceeds maximum threshold of ₹200,000",
        "Category 'OBC' is not eligible (Eligible: MINORITY)"
      ],
      "matched_criteria": [
        "Enrolled student status verified",
        "Gender 'FEMALE' satisfies scheme criteria",
        "Applicable across all Indian States & UTs"
      ]
    }
  ]
}
```

---

### Error Responses

#### 400 Bad Request (Validation Failure)
Returned when payload violates schema constraints (e.g. query length > 1,000 chars, invalid types):
```json
{
  "error": "Validation Error",
  "message": "Invalid request parameters.",
  "details": [
    {
      "type": "less_than_equal",
      "loc": ["age"],
      "msg": "Input should be less than or equal to 120",
      "input": 150
    }
  ]
}
```

#### 400 Bad Request (Missing JSON Content-Type)
```json
{
  "error": "Bad Request",
  "message": "Content-Type must be application/json"
}
```

---

## 2. Health & Diagnostics Endpoint

### `GET /health`
Returns system diagnostics, model availability, and scheme catalog size.

- **Status Code**: `200 OK`
- **Response**:
```json
{
  "service": "scheme_finder",
  "status": "healthy",
  "timestamp": "2026-11-17T07:15:22.123456+00:00",
  "model_loaded": true,
  "model_version": "1.0.0",
  "schemes_catalog_count": 25
}
```

