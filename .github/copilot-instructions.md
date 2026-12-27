# Copilot instructions for mdaily2026

- Work within `C:\src\gitprojects\mdaily2026`.
- Read `AGENTS.md` before changing the project; treat it as durable agent memory.
- This project crawls dated Macau Daily editions. Do not confuse it with the `macaodaily.cn` instant-news crawler.
- Preserve the Macau date/time behavior and the `.macao-toc-all .macao-toc-item` parsing model.
- Preserve desktop and mobile reading modes and PWA files, and keep `.nojekyll` so GitHub Pages serves files as static HTML.
- Use `C:\Application\python\python.exe` for Python commands (dependencies in `requirements.txt`).
- Validate changes with `fetch_mdaily.py --date 2026-12-27`, then a local HTTP server check.
- Keep article cache compatibility with `data/article_cache.json`.
- Never commit the reading password. `auth.json` holds only a salted PBKDF2 hash; it is produced by the local-only `make_auth.py` (git-ignored), and `fetch_mdaily.py` only reads it.
- The published site is `https://markwong20211010.github.io/mdaily2026/`, rebuilt from `main` by `.github/workflows/daily-update.yml`.
