# Deployment Guide (Free Hosting)

This app is a standard Streamlit + SQLite application and can be deployed on either **Hugging Face Spaces** or **Render** on a free tier.

> **Note on SQLite persistence:** Free ephemeral containers (both HF Spaces and Render free tier) reset local disk on restart/redeploy. That is fine for a demo; for council production, point `DB_PATH` to a persistent volume or swap SQLite for managed Postgres.

---

## Option 1: Hugging Face Spaces (Recommended)

1. Create a new Space at [huggingface.co/spaces](https://huggingface.co/spaces) and choose **Streamlit** as the SDK.
2. Ensure the Space repository contains:
   ```text
   app.py
   requirements.txt
   src/
     __init__.py
     config.py
     duplicates.py
     extractor.py
     schemas.py
     storage.py
     validator.py
   ```
   *(Optional: `results.json` if you want the Metrics page pre-populated on deploy.)*
3. In the Space **Settings -> Variables and secrets**, set:
   - Secret: `GEMINI_API_KEY` = your Google Gemini API key
   - Secret or Variable (optional): `GEMINI_MODEL` = `gemini-3.5-flash-lite`
4. HF Spaces will install `requirements.txt` and run `streamlit run app.py` automatically. On first start with no existing database, `InvoiceStore` automatically creates `invoices.db` with empty `invoices` and `audit_log` tables.

---

## Option 2: Render (Free Web Service)

1. Create a new **Web Service** on [render.com](https://render.com) connected to your GitHub repo.
2. Set:
   - **Runtime:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `streamlit run app.py --server.port $PORT --server.address 0.0.0.0`
3. Under **Environment**, add:
   - `GEMINI_API_KEY` = your Google Gemini API key
   - `GEMINI_MODEL` = `gemini-2.5-flash`
4. Deploy and open the generated `*.onrender.com` URL.
