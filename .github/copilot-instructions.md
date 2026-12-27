# Copilot instructions for mdaily2026

- Work within `E:\sam\python-project\news\mdaily2026`.
- Read `AGENTS.md` before changing the project; treat it as durable agent memory.
- This project crawls dated Macau Daily editions. Do not confuse it with the `macaodaily.cn` instant-news crawler.
- Preserve the Macau date/time behavior and the `.macao-toc-all .macao-toc-item` parsing model.
- Preserve desktop and mobile reading modes and PWA files.
- Use `E:\sam\python-project\.venv\Scripts\python.exe` for Python commands.
- Validate changes with `fetch_mdaily.py --date 2026-12-27`, then a local HTTP server check.
- Keep article cache compatibility with `data/article_cache.json`.
