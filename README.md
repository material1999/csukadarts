# CsukaDarts

League and tournament site for the Csuka Utca Invitational Masters.
Built with Astro; statistics are generated from CSV files with Python and pandas.

## Adding a round

1. Add `public/results/<year>/roundN.csv`.
2. Add the round's rows to `public/results/bonus_points.csv`.
3. Commit and push to `main`.

The site rebuilds and goes live once the build finishes. If the build fails,
the previous version stays online; check the build log in Cloudflare.

## Running a round

The local app in [tournament/](tournament/README.md) schedules a round, records
the results and writes the two files above.

## Local preview

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/update_data.py
npm install
npm run dev
```

## Deployment

Hosted on Cloudflare Workers (static assets), connected to this repository.
Settings in the Cloudflare dashboard:

| Setting           | Value                                                                            |
| ----------------- | -------------------------------------------------------------------------------- |
| Project name      | `csukadarts` (must match `name` in `wrangler.jsonc`)                             |
| Production branch | `main`                                                                           |
| Build command     | `pip install -r requirements.txt && python scripts/update_data.py && npm run build` |
| Deploy command    | `npx wrangler deploy`                                                            |

Python and Node versions are set in `.python-version` and `.nvmrc`.
