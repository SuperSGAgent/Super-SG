# SPEC-033 — Direct acquisition sources only

## Goal

Remove the 99.co authorized-file importer and expose only sources that the
application can collect directly within their verified public-access boundary.

## Contract

- Remove the 99.co API endpoint, parser, repository commands, Web controls,
  types, fixtures, and executable adapter registration.
- Retire every `99co_authorized` source row. Do not delete acquisition jobs,
  revisions, Review decisions, or raw evidence.
- Source management returns enabled sources only, so retired source rows cannot
  be scheduled or used to create new jobs.
- Keep RentInSingapore as a low-frequency local public-page source.
- Keep Hozuko as a bounded manual source restricted to its published rental
  sitemap and public listing pages.
- Review remains mandatory before any collected listing reaches the core
  database.

## Non-goals

- Circumventing bot controls, CAPTCHA, login, paywalls, robots policy, or source
  terms.
- Treating a local runtime as permission to scrape a prohibited source.
- Deleting immutable historical evidence.
