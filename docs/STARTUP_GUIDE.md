# 🚀 DEMN App - Startup Guide

Complete guide to run the app locally, share via ngrok, and deploy to production.

---

## 📋 Prerequisites

Make sure you have these installed:
- ✅ Node.js (v18+)
- ✅ Python (3.10+)
- ✅ Redis (via WSL)
- ✅ ngrok (for public URL sharing)

---

## 🎯 Three Modes Available

| Mode | Use Case | Frontend Serving |
|------|----------|------------------|
| **Local Dev** | Daily development | `npm run dev` (Vite) |
| **ngrok Share** | Share with friends | Flask serves build |
| **Production** | Live deployment | Vercel + Railway |

---

## 🖥️ MODE 1: LOCAL DEVELOPMENT

Use this for daily development on your laptop.

### Terminal 1: Redis Server (WSL)

```bash
redis-server
```

### Terminal 2: Flask Backend

```powershell
cd C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\backend
C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\demn\Scripts\python.exe run.py
```

### Terminal 3: Celery Worker

```powershell
cd C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\backend
C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\demn\Scripts\celery.exe -A celery_app worker --pool=solo -l info
```

### Terminal 4: Frontend Dev Server

```powershell
cd C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\frontend
npm run dev
```

### 🎯 Access: `http://localhost:3000`

---

## 🌐 MODE 2: NGROK SHARING

Use this to share the app with friends temporarily.

### Step 1: Start Redis (WSL)

```bash
redis-server
```

### Step 2: Build Frontend (only if code changed)

```powershell
cd C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\frontend
npm run build
```

### Step 3: Start Backend with SERVE_FRONTEND flag

```powershell
cd C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\backend
$env:SERVE_FRONTEND="true"; C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\demn\Scripts\python.exe run.py
```

### Step 4: Start Celery Worker

```powershell
cd C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\backend
C:\Users\Aftab\Desktop\DEMN-BACK-FRONT\demn\Scripts\celery.exe -A celery_app worker --pool=solo -l info
```

### Step 5: Start ngrok

```powershell
ngrok http 5000
```

### 🎯 Share the `https://xxx.ngrok-free.app` URL!

---

## 🚀 MODE 3: PRODUCTION DEPLOYMENT

Deploy frontend to Vercel, backend to Railway.

### Frontend (Vercel)

1. Push code to GitHub
2. Connect repo to Vercel
3. Set build settings:
   - Framework: Vite
   - Build Command: `npm run build`
   - Output Directory: `dist`
4. Add environment variable:
   ```
   VITE_API_URL=https://your-backend.railway.app
   ```

### Backend (Railway)

1. Connect repo to Railway
2. Set root directory: `backend`
3. Add environment variables:
   ```
   DATABASE_URL=your_postgres_url
   REDIS_URL=your_redis_url
   JWT_SECRET_KEY=your_secret
   GEMINI_API_KEY=your_api_key
   CORS_ORIGINS=https://your-frontend.vercel.app
   ```

---

## ⚡ Quick Commands Reference

### Local Development
```powershell
# Terminal 1 (WSL)
redis-server

# Terminal 2
cd backend; python run.py

# Terminal 3
celery -A celery_app worker -Q fact_checking -n fact_worker@%h --pool threads --concurrency 8 --loglevel INFO     

# Terminal 4 
celery -A celery_app worker -Q maintenance -n maintenance_worker@%h --pool threads --concurrency 2 --loglevel INFO

#Terminal 5
celery -A celery_app beat --loglevel INFO

# Terminal 6
cd frontend; npm run dev
```

### ngrok Sharing
```powershell
# Terminal 1 (WSL)
redis-server

# Terminal 2 (with SERVE_FRONTEND)
cd backend
$env:SERVE_FRONTEND="true"; python run.py

# Terminal 3
celery -A celery_app worker -Q fact_checking -n fact_worker@%h --pool threads --concurrency 8 --loglevel INFO     

# Terminal 4 
celery -A celery_app worker -Q maintenance -n maintenance_worker@%h --pool threads --concurrency 2 --loglevel INFO

#Terminal 5
celery -A celery_app beat --loglevel INFO 

# Terminal 6
ngrok http 5000
```

---

## 🔧 Troubleshooting

### Redis not connecting
```bash
redis-cli ping  # Should return: PONG
```

### Port already in use
```powershell
Get-NetTCPConnection -LocalPort 5000 | Select-Object OwningProcess
Stop-Process -Id <PID> -Force
```

### ngrok "tunnel already exists"
```powershell
Get-Process ngrok | Stop-Process -Force
ngrok http 5000
```

### Frontend not loading on ngrok
1. Make sure `npm run build` was run
2. Make sure `SERVE_FRONTEND=true` is set
3. Check if `frontend/dist` folder exists

---

## 📱 Mobile Testing

| Network | URL |
|---------|-----|
| Same WiFi | `http://YOUR_IP:3000` |
| Different Network | ngrok URL |

Find your IP: `ipconfig` → IPv4 Address

---

## ⚠️ ngrok Free Tier Limits

- URL changes every restart
- Max 8 hours session
- Only 1 tunnel at a time

---

## 🛑 Stopping Everything

```
1. Ctrl+C → ngrok
2. Ctrl+C → frontend (if running)
3. Ctrl+C → celery
4. Ctrl+C → backend
5. Ctrl+C → redis
```

---

## 🎯 Summary

```
LOCAL DEV   → npm run dev                    → localhost:3000
NGROK SHARE → SERVE_FRONTEND=true + ngrok    → ngrok URL
PRODUCTION  → Vercel + Railway               → your-domain.com
```

Happy D.E.M.N! 🚀
