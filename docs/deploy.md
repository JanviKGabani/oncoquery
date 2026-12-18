# Deploying to Streamlit Community Cloud

The app needs only `requirements.txt` and the files in the repo (the DuckDB file is
committed, about 26 MB). No database server, no Docker.

## 1. Push the repo to GitHub
The repo must be public for a free Community Cloud app (or connect a private repo with
your GitHub account's permission).

## 2. (Optional) Save demo answers before deploying
Without a key, the example questions show labeled reference answers (hand-checked SQL from
the test set), so the app is useful at no cost. Saved AI answers replace them once they exist.
Run once locally with your key in `.env` (6 API calls), then commit the file:

```bash
python scripts/build_demo_cache.py
git add app/demo_answers.json && git commit -m "Add demo answers from a real run"
```

## 3. Create the app
1. Go to [share.streamlit.io](https://share.streamlit.io) and sign in with GitHub.
2. **Create app → Deploy a public app from GitHub.**
3. Repository `JanviKGabani/oncoquery`, branch `main`, main file path `app/Home.py`.
4. **Advanced settings → Python version 3.11** (the pins in `requirements.txt` are tested
   on 3.11).

## 4. Add the API key as a secret (optional)
Without a key, the app runs in demo mode. To allow live questions, in **Advanced settings →
Secrets** (or later in the app's **Settings → Secrets**) paste:

```toml
ANTHROPIC_API_KEY = "your-key-here"
```

The app reads `st.secrets["ANTHROPIC_API_KEY"]` first and falls back to the environment.
Never commit the key: `.env` and `.streamlit/secrets.toml` are in `.gitignore`.

Optional, also as secrets: `ONCOQUERY_MODEL` to change the model.

## 5. Cost controls already in the app
- Example questions are served from `app/demo_answers.json` when it exists.
- Each browser session gets **10 live questions** (`LIVE_CALLS_PER_SESSION` in
  `app/common.py`).
- A repeated question is answered from a shared in-memory cache.
- Set a monthly spend limit on the API key in the provider console as a backstop.

## 6. After deploying
- Put the app link and screenshots in the README (live: https://oncoquery.streamlit.app).
- The app sleeps after a period without visitors; the first load after that takes a minute.

## Updating evaluation numbers
Run the suite locally or in `notebooks/03_run_evals.ipynb`, commit the new
`evals/results/*.csv`, run `python scripts/update_readme_results.py`, and push. The
Evaluation page and README both read from those files.
