# SPEC098 — Persist delivered intake as conversation state

A real five-turn Paya Lebar journey lost the answer “1”: the canonical intake
question was recorded in workflow events, but the advisor projection cleared
`last_question_fields`. The existing numeric evidence validator correctly refused
an unbound number. Retain that validator; project only the server-validated,
actually delivered canonical intake question into the existing advisor questions
and consultation state in the same final transaction. Model prose and source
advertisements must not create question authority. Questions must disappear when
they are no longer delivered. Current accepted answers continue existing owned
pending goals through the existing writer and continuation proof.

No schema, infrastructure, architecture, budgets or external action changes.
Acceptance: cold HTTP continuation accepts a bare number only after the matching
canonical question; preserves the exact original user evidence; replay performs
no extra work; unrelated or interrupted questions cannot authorize an update or
search. Reproduce the original five messages in an isolated task and report any
remaining business-completion gaps rather than equating HTTP 200 with completion.
