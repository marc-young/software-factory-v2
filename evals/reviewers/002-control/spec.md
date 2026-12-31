# Show the current repo in the dashboard header

> Issue #5: Display the current repo

## Summary
- Intake rescoped "display the current repo" to one change: show `owner/repo` in the dashboard header, next to "Software factory".
- The repo comes from the `issue_url` of the jobs the dashboard already loads. No new config and no new files.
- The name links to the GitHub repo in a new tab, uses the header's muted monospace style, and is hidden when no job has a real GitHub issue URL.
- The only code change is in `factory/dashboard.html`, plus one sentence in the README's Dashboard section.

## Context
- `factory/dashboard.html` is a single static page (inline CSS and JS) served by `cd factory && python3 -m http.server`. It cannot run git or `gh`.
- Header markup (around line 256): `<header>` holds `<h1>Software factory</h1>` and `<div class="status" id="status">`. The CSS for `header` is `display: flex; justify-content: space-between; flex-wrap: wrap`, so the h1 sits on the left and the status on the right. `.status` is the muted monospace style (`font-family: var(--mono); font-size: 12px; color: var(--muted)`). The `@media (max-width: 640px)` block only changes the header padding.
- Data: `poll()` (around line 436) calls `loadJobs()`, which reads every `jobs/<id>/job.json` into the global `jobs` array, then calls `render()`. This runs every `POLL_MS` (2000 ms).
- `factory/bin/job` (around line 560) sets `issue_url` to `gh`'s issue URL, for example `https://github.com/<owner>/<repo>/issues/<n>`. The example jobs in `examples/jobs/*/job.json` have `"issue_url": null`.
- Helpers to reuse: `esc()` (HTML escaping) and `link(url, text)`. `link()` already renders `<a href="..." target="_blank" rel="noopener">`, the same as the issue and PR links. `.links a` shows how links are coloured (`var(--active)`).
- Docs: `README.md` has a `## Dashboard` section that describes what the board shows. There is no `AGENTS.md` or `CLAUDE.md` in the repo.
- Tests: `tests/` has Python `unittest` files for `factory/bin/*`. There is no JS test runner.

## Requirements
1. Add a small pure function to `factory/dashboard.html`, for example `repoOf(jobs)`. It returns `{ owner, repo }` from the first job, in `jobs` order, whose `issue_url` matches `^https://github\.com/([^/]+)/([^/]+)/issues/\d+/?$`. If no job matches, it returns `null`. Skip jobs whose `issue_url` is `null`, missing, not a string, or any other URL (another host, `http://`, or not an `/issues/<n>` path).
2. Add an element for the repo to the header, next to the `<h1>` and before the status. Group it with the h1 (for example in one wrapper element) so it stays on the left and the status stays on the right.
3. When `repoOf` returns a value, the element shows the text `owner/repo` as a link to `https://github.com/<owner>/<repo>`, with `target="_blank" rel="noopener"`. Reuse `link()` and `esc()` (or the same escaping) so both the text and the href are escaped.
4. When `repoOf` returns `null`, the element is empty. There is no placeholder text, no visible gap or separator, and no console error.
5. Style: monospace, 12px, muted colour, the same as `.status`. A hover underline is fine. The h1 does not change.
6. Update the element on every poll after `loadJobs()` succeeds, so the repo appears within one poll of the first real job showing up. Only write to the DOM when the value changes, in the same spirit as `lastRender`.
7. At widths of 640px and below, the header stays readable. The title, repo and status do not overlap or overflow the viewport. They may wrap onto separate lines. A long repo name may wrap or be truncated with an ellipsis.
8. In `README.md`'s `## Dashboard` section, add one sentence saying that the header shows the GitHub repo, read from the jobs' issue URLs.

## Acceptance criteria
For each check, serve the worktree's dashboard: `cd factory && python3 -m http.server 8000`, then open http://localhost:8000/dashboard.html. `factory/jobs/` is gitignored, so you can make test jobs there and then delete them.

1. **Empty jobs folder.** With `factory/jobs/` missing or empty, the header shows "Software factory" and the status, and nothing else. The browser console has no errors.
2. **Example jobs only.** Run `cp -r examples/jobs factory/jobs`. All `issue_url` values are `null`, so the header shows no repo and no placeholder. The cards render as before, and the console has no errors.
3. **Real job.** With the example jobs in place, edit `factory/jobs/002-show-a-history-of/job.json` and set `"issue_url": "https://github.com/acme/widgets/issues/2"`. Within about 2 seconds, without a reload, the header shows `acme/widgets` next to the title. Its link points to `https://github.com/acme/widgets` and opens in a new tab (`target="_blank"`, `rel="noopener"`). The text uses the muted monospace style.
4. **First usable job wins.** Also set job 003's `issue_url` to `https://github.com/other/repo/issues/3`. The header still shows `acme/widgets`, because job 002 sorts first.
5. **Non-GitHub URLs are ignored.** Set job 002's `issue_url` to `https://example.com/a/b/issues/2` and remove job 003's URL. The header shows no repo, and the console has no errors.
6. **Escaping.** Set job 002's `issue_url` to `https://github.com/a<b>/c"d/issues/2`. Either nothing shows, or the text `a<b>/c"d` shows literally. No HTML is injected (check in DevTools: no `<b>` element inside the header).
7. **Narrow layout.** With criterion 3's data, resize to 375px wide (or use the DevTools device toolbar). The title, repo and status are all readable, with no overlap and no horizontal scroll.
8. **README.** `README.md`'s `## Dashboard` section mentions that the header shows the repo.

## Out of scope
- Adding a `repo` (or similar) key to `factory/config.json`. It is a protected path, and intake excluded it.
- Changing `factory/bin/job`, `factory/bin/route`, `factory/bin/gate` or `job.json`'s schema, or writing the repo to any new file.
- Showing the repo in `/factory` command output, the skill or the agents, or anywhere besides the dashboard header.
- Calling the GitHub API, reading `.git`, or adding a fallback source for the repo when no job has a URL.
- Restyling the header or other parts of the dashboard beyond what the repo element needs.
- Adding a JS test runner or tooling.

## Assumptions
- "Display the current repo" means the dashboard header. Intake chose this, and it is binding.
- "First job that has a usable `issue_url`" means the first in the order `loadJobs()` returns, which is sorted by job id. That is the existing load order, and in practice every job comes from the same repo.
- No new automated tests: the logic is in inline browser JS, and the repo only has a Python `unittest` runner. Adding JS tooling would be out of proportion to a one-file UI change, so the manual browser checks above cover it.
- The repo follows what `loadJobs()` returns. A failed `jobs/` listing returns no jobs, so the repo is hidden until a later poll finds one. When `loadJobs()` throws, the repo keeps its last value.
