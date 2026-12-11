# Changelog

## 0.9.0 preview — 2026-12-11

- Add a unified paper review ZIP containing generic records, tables, figures, evidence and hash manifests.
- Associate registered tables by exact PDF hash and preserve independent review states, omissions and original reported values.
- Include table structure/binding histories; block stale bindings after table revisions.
- Add continuous curve/spectrum tracing, independent panel/trace review and manually sourced peak intensity/FWHM fields.
- Add generic table/figure contracts, table bindings and material profiles; include profile resources in the source package.
- Fix figure export when independent peak candidates have no review decision.
- Update English UI and Chinese workflow documentation.

Validation: 415 offline tests passed in the clean source package, along with synthetic release smoke checks, TypeScript checks, production UI build and compiled-page/profile loading. These checks do not establish scientific extraction accuracy. The private case-specific benchmark and its tests are excluded.

Limitations: table candidates require registration and review; continuous tracing is color-assisted; ambiguous low-resolution images remain review tasks. No automatic phase identification, background model training, universal OCR or validated unattended bulk extraction. Scientific research data and private validation runs are excluded.

## 0.8.1 preview

Initial experimental paper extraction and human review release.
