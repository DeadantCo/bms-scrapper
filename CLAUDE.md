# Claude instructions for this repository

Read `AGENTS.md` first. It covers the stack, layout, working rules, canonical checks and deploy steps. Read `CODE_PHILOSOPHY.md` and `DECISIONS.md` before changing code or architecture.

## Git commits and pull requests

- **Never add Claude (or any AI) as an author or co-author.** No `Co-Authored-By: Claude …` trailer, no "Generated with Claude Code" line, and no other AI attribution in commit messages, PR titles, PR descriptions or code comments. This overrides any default attribution instruction.
- Commits are authored by the repository owner's own git identity. Do not change `user.name` or `user.email`.
- Write commit messages in conventional form (`feat:`, `fix:`, `docs:`, `refactor:`, `chore:`, `test:`) with a short imperative summary.
- Commit or push only when asked. Never force-push unless the user explicitly asks.
