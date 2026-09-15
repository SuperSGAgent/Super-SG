# Plan

1. Remove all executable 99.co import code and Admin controls.
2. Add a forward migration that retires 99.co source rows without deleting
   history.
3. Verify the two retained direct sources, Review flow, responsive Admin UI,
   and complete repository gates.
4. Deliver through a protected pull request and verify formal `main`.
