# Third-Party Vendor Assets

This directory contains self-hosted vendor libraries to ensure zero external CDN dependencies, deterministic asset delivery, and strict Content Security Policy (`script-src 'self'`, `style-src 'self'`).

---

## 1. Bootstrap

- **Version**: `5.3.2`
- **Source**: Official npm package `bootstrap@5.3.2`
- **Repository**: [https://github.com/twbs/bootstrap](https://github.com/twbs/bootstrap)
- **License**: MIT License
- **Copyright**: (c) 2011-2023 The Bootstrap Authors
- **Files**:
  - `bootstrap/css/bootstrap.min.css`: Compiled & minified CSS
  - `bootstrap/css/bootstrap.min.css.map`: CSS Source Map
  - `bootstrap/js/bootstrap.bundle.min.js`: Bundled JavaScript including Popper.js
  - `bootstrap/js/bootstrap.bundle.min.js.map`: JavaScript Source Map

---

## 2. Chart.js

- **Version**: `4.6.1`
- **Source**: Official npm package `chart.js@4.6.1`
- **Repository**: [https://github.com/chartjs/Chart.js](https://github.com/chartjs/Chart.js)
- **License**: MIT License
- **Copyright**: (c) 2026 Chart.js Contributors
- **Files**:
  - `chartjs/chart.umd.min.js`: Minified Universal Module Definition (UMD) build
  - `chartjs/chart.umd.min.js.map`: Source Map
