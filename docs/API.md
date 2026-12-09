# Checker HTTP API

The public API accepts JSON at `POST /api/recommend`. Form CSRF protection applies to the web interface. API calls are exempt and remain rate limited.

## Paginated recommendations

Send a natural-language `query` or structured profile fields. Structured inputs include age, annual household income in INR, category, community, gender, state, education_level, and optional student, disability, bpl, minority, widow, senior_citizen, farmer and rural answers. Missing or null optional answers mean Unknown. Query input takes precedence if supplied.

At least two of age, income, category and state must be known. Age accepts 0–120, income 0–100,000,000, and query length is limited to 1,000 characters. Unknown request keys are rejected.

```json
{
  "age": 22,
  "income": 200000,
  "page": 1,
  "page_size": 20,
  "include_ineligible": false
}
```

- `page` defaults to 1 and accepts integers from 1 through 1,000,000. Requests beyond the last page clamp to the last page.
- `page_size` defaults to 20 and accepts integers from 1 through 50.
- `include_ineligible` defaults to false. When enabled, disqualified results follow all recommendations in the same pagination sequence.
- Repeat the profile and pagination controls in the JSON request body for each page.

Each response contains `eligible_schemes` and `ineligible_schemes`. Their combined length is at most `page_size`. A recommendation appears once and carries its `status`, ID, name, relevance, matched and unknown criteria, source links and application information.

Ordering places Likely eligible before Possible, with descending independent evidence count and score within each tier. Disqualified records retain catalog order. Pages are recalculated using the current catalog and model, so a deployment or catalog update can change ordering between requests.

The response also includes the following metadata.

| Field | Meaning |
| --- | --- |
| page, page_size | Effective page and requested maximum records |
| total_items, total_pages, has_next | Pagination across all selected tiers |
| total_eligible | All Likely eligible plus Possible records |
| likely_eligible_count, possible_count | Catalog-wide counts after profile evaluation |
| total_ineligible, not_eligible_count | Disqualified count, even when detail is excluded |
| citizen_profile, missing_fields | Evaluated profile and missing input notices |

An empty result has page 1, total_pages 1, total_items 0, has_next false and empty result lists. Counts describe the entire evaluated result set, while detail arrays describe the current page.

## Migration from unbounded responses

This change removes the duplicated `likely_eligible_schemes`, `possible_schemes`, `likely_eligible` and `possible` arrays. Clients should read `eligible_schemes` and group its items by `status`. Follow `has_next` and increment `page` to retrieve further results. Opt-in ineligible details also require pagination. The server-rendered frontend uses its own POST pagination.

## Errors and privacy

- HTTP 400 indicates invalid JSON, content type, fields or pagination bounds. Validation details identify field locations and error types.
- HTTP 413 indicates a request body above the configured limit.
- HTTP 422 indicates insufficient profile information.
- HTTP 429 indicates a rate limit.

Profile responses carry `Cache-Control: no-store`. Submit profiles in request bodies. Avoid logging request bodies in API clients or reverse proxies.

## Health

`GET /health` reports service status, timestamp, model availability/version, catalog count and snapshot month. A missing model uses heuristic scoring. Health currently reports HTTP 200 even if catalog loading fails, with count 0 and a null snapshot.
