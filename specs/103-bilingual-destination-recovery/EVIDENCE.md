# Actual user empty-result investigation

Original task `97e59741-5c15-44d1-bdbe-e4364fa245fe`, seven turns:
Chinatown private room, about S$1300, one occupant, workplace 珍珠坊.
No listing search occurred. Literal Chinese lookup failed; the proposed English
name incorrectly referred to People's Park Centre. The subsequent station hint
was not executable destination refinement. Original task remains unchanged.

Name sources: [People's Park Complex](https://chinatown.sg/shop/peoples-park-complex/)
and [People's Park Centre](https://chinatown.sg/shop/peoples-park-centre/).
Live OneMap name/address roundtrip resolves 珍珠坊 to the Complex at 1 Park Road.
Coordinates remain provider evidence, never catalog constants.

Actual four-turn replay `02d9f580-c504-4e1d-9a47-bf85c17a3966` reached real listing
search on the workplace answer: 11 current leads, followed by a commute-mode
question. No user requirement was relaxed or translated in stored preferences.
An earlier replay had one upstream model failure; retained, not counted as a pass.

Extended replay discovered exhausted continuation hiding all current rows after
a refusal. After the paging fix, the same test task re-exposes 11 current rows;
explicit new-options exhaustion remains unchanged. This does not establish fit.

Validation: 195 place/destination/intake/refinement regression tests; 33 subsequent
continuation/discovery/feedback-refinement tests. Ruff across backend src/tests and
diff whitespace check passed. No frontend changes or schema changes.

Private raw requests, responses, cold reads, tools and events:
`~/.local/share/super-sg-acceptance-103/` (not committed).

## Remaining acceptance gap

The extended walking-15-minutes/refused-gender scenario still has no verified
complete match. Several source advertisements omit explicit monthly period or
party-price proof. These must not be represented as known monthly totals merely
to populate recommendations. The location/search dead end is repaired, but full
matching acceptance is NOT certified by this release. Generic unknown-place
nearby-station refinement and upstream failure recovery still need broader work.
