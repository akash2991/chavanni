# Our own screens

This fork has its own look. Upstream's screens stay exactly as upstream has them, so a pull merges without conflicts, and every other change of upstream's reaches our screens too.

## The rule

- Upstream's frontend files stay as upstream has them. Ours live in `frontend/src/v2`, with browser tests in `frontend/e2e/v2`.
- Share everything that isn't looks: the API client, hooks, figures, forms, `components/ui`, charts and themes. Import upstream's file; don't copy it.
- If a shared file must change for both, change upstream's file, keep it small, and count its lines under `changed` in `v2/upstream.json`. That number may only go down.
- Fixes to figures, privacy, security, accessibility and behaviour are always carried over. How a screen looks is the user's choice.

## Where things are

| Path | What it is |
| --- | --- |
| `src/main.tsx` | Upstream's entry. One import differs: it starts `v2/ui.tsx`. |
| `v2/ui.tsx`, `v2/choice.ts` | Load our app or upstream's, whichever this browser chose. Ours is the default. Each loads only its own code, and both must stay under the first-page limit. |
| `v2/OriginalApp.tsx` | Upstream's whole app, sidebar included, under a strip with **Show new screens**. |
| `v2/pages`, `v2/components`, `v2/hooks`, `v2/lib` | Screens and parts we wrote. |
| `v2/adapted` | Copies of upstream files that must look different on our side, at the same path as upstream's. Our app is `v2/adapted/App.tsx`. |
| `v2/components/files` | **Import & export → Files**, which stands in for upstream's **Inbox → History** (`InboxHistoryTab.tsx`) and has our files check in the same list. `movedTab` in `v2/lib/filesPage.ts` sends the old addresses there. |
| `v2/upstream.json` | The upstream commit our copies hold, which upstream files each of our screens stands in for, and the decisions. |

## Pull upstream

Work in a worktree, never in the checkout that runs the app.

```bash
git fetch origin
git merge origin/main
./scripts/worktree.sh bootstrap
./scripts/update-openapi.sh
uv run python scripts/ui_upstream.py carry
uv run python scripts/ui_upstream.py check
```

1. `carry` merges upstream's changes to a copied file into our copy. Where both changed the same lines it leaves conflict markers to settle.
2. `check` lists upstream's frontend commits. Those in shared files arrive by themselves. Each of the rest, and each new page our app doesn't use, needs an entry in `v2/upstream.json`:
   - under `decisions`, by full commit id: `carried`, `not_needed`, or `waiting` for a visual change the user has yet to choose, each with a reason;
   - under `stands_for`, for a new upstream file one of our screens replaces.
3. Show the user what is `waiting`, with pictures of both, and let them accept, adapt or skip it.
4. Run `./scripts/check.sh`. Its static part runs `check` too, so a pull can't pass with something undecided.

`waiting` entries stay in the record through later pulls; other decisions are cleared by the next `carry`.

## Tests

- Upstream's browser tests run on upstream's app, unchanged. Ours are in `e2e/v2`; `e2e/v2/adapted` has the upstream ones reworded for our screens.
- `vitest.adapted.config.ts` runs upstream's own component tests against our copies.
- `scripts/check_ui_sizes.mjs` checks the first-page size of both apps.
