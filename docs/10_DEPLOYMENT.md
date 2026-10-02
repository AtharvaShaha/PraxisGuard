# 10_DEPLOYMENT.md: Environment & Launch

## Environment Variables (`.env`)
```env
DATABASE_URL=postgresql://[user]:[password]@[host]:5432/postgres?sslmode=require
GEMINI_API_KEY=your_gemini_key
N8N_WEBHOOK_URL=optional_webhook_url