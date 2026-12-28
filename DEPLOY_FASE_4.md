# Panduan Deploy Alter Shark Agent — Fase 4 (Full Merged)

## 1. Pembagian Folder di Dalam ZIP
- `api/` & `backend/` + `vercel.json` + `requirements.txt` + `.gitignore` -> **Repository GitHub & Vercel**
- `web-command-center/` (`index.html`, `style.css`, `app.js`, `config.js`) -> **InfinityFree (`htdocs/`)**

## 2. Environment Variables di Vercel
Pastikan variabel berikut terpasang di Vercel -> Settings -> Environment Variables:
- `GEMINI_API_KEY`
- `GROQ_API_KEY`
- `OPENROUTER_API_KEY`
- `DATABASE_URL`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_VAULT_CHANNEL_ID`
- `GOOGLE_SERVICE_ACCOUNT_JSON`
- `GOOGLE_SHEET_ID`
- `DISCORD_APPLICATION_ID`
- `DISCORD_PUBLIC_KEY`
- `DISCORD_BOT_TOKEN`
- `DISCORD_OWNER_ID`
- `OWNER_DISCORD_USERNAME` (isi `xunozu`)
