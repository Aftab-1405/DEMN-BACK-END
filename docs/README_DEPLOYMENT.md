# 🚀 Render Deployment - Quick Start

This Flask backend is **NOW READY** for deployment on Render's free tier!

## 📁 New Files Created

1. **[render.yaml](render.yaml)** - Render service configuration
2. **[start.sh](start.sh)** - Startup script for all services
3. **[DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)** - Complete deployment guide (30+ pages)
4. **[DEPLOYMENT_CHECKLIST.md](DEPLOYMENT_CHECKLIST.md)** - Quick 30-minute deployment checklist
5. **[.env.production.example](.env.production.example)** - Production environment template
6. **[validate_env.py](validate_env.py)** - Environment validation script
7. **[.gitignore](.gitignore)** - Protects sensitive files

---

## ⚡ Quick Start (Choose One)

### Option 1: Fast Track (30 minutes)
Follow the [DEPLOYMENT_CHECKLIST.md](DEPLOYMENT_CHECKLIST.md) for a step-by-step checklist.

### Option 2: Detailed Guide
Read the complete [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) for comprehensive instructions.

---

## 🎯 What's Included

Your deployment will run **all 5 services** in a single free container:

1. ✅ **Flask API** (Gunicorn with 2 workers)
2. ✅ **Celery Worker** (fact_checking queue - 4 threads)
3. ✅ **Celery Worker** (maintenance queue - 2 threads)
4. ✅ **Celery Beat** (periodic task scheduler)
5. ✅ **Redis** (via Upstash free tier)

---

## 📋 Prerequisites

### Required (Free Accounts):
- ✅ **GitHub** - Your code is already here
- ⬜ **Render** - Sign up at https://render.com
- ⬜ **Upstash Redis** - Sign up at https://upstash.com

### Already Configured:
- ✅ **Neon PostgreSQL** - You're already using it
- ✅ **Gemini API** - You have the API key

---

## 🚦 Before You Deploy

### 1. Validate Your Environment

Run the validation script to check your current setup:

```bash
cd backend
python validate_env.py
```

This will check all environment variables and highlight any issues.

### 2. Security Checklist

**CRITICAL**: Change these before deployment:

- [ ] Generate new `SECRET_KEY`
- [ ] Generate new `JWT_SECRET_KEY`
- [ ] Set `CORS_ORIGINS` to your frontend URL (not "*")
- [ ] Never commit `.env` file to git

Generate secure keys:
```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

---

## 📖 Deployment Steps Summary

### 1️⃣ Setup Upstash Redis (5 min)
- Create free Redis database at https://upstash.com
- Copy connection URL
- Will use for 4 different Redis databases (DB 0-3)

### 2️⃣ Push to GitHub (2 min)
```bash
git add .
git commit -m "Add Render deployment configuration"
git push origin main
```

### 3️⃣ Create Render Service (3 min)
- Login to Render
- Create new Web Service
- Connect your GitHub repo
- Select "Free" plan

### 4️⃣ Set Environment Variables (10 min)
- Copy from [.env.production.example](.env.production.example)
- Set in Render Dashboard
- Use your Upstash Redis URLs
- Use strong SECRET_KEY and JWT_SECRET_KEY

### 5️⃣ Deploy (5 min)
- Click "Create Web Service"
- Wait for deployment
- Verify health checks

**Total Time**: ~30 minutes

---

## 🔍 Health Checks

After deployment, verify these endpoints:

```bash
# Your backend URL will be: https://YOUR-SERVICE-NAME.onrender.com

# 1. Overall health
curl https://YOUR-SERVICE-NAME.onrender.com/api/health

# 2. Database
curl https://YOUR-SERVICE-NAME.onrender.com/api/health/database

# 3. Redis
curl https://YOUR-SERVICE-NAME.onrender.com/api/health/redis

# 4. Celery workers
curl https://YOUR-SERVICE-NAME.onrender.com/api/health/celery
```

All should return `{"status": "ok", ...}`

---

## ⚠️ Free Tier Limitations

### Render Free Tier:
- 🕐 Spins down after **15 minutes** of inactivity
- ⏱️ First request takes **~30 seconds** to wake up
- 💾 **512MB RAM** limit
- ⏰ **750 hours/month** (enough for 24/7)

### Upstash Redis Free Tier:
- 📊 **10,000 commands/day** (monitor usage)
- 💿 **256MB storage**
- 🌍 Single region

### Tips to Optimize:
1. **Keep warm**: Use UptimeRobot to ping every 5 minutes
2. **Reduce concurrency**: If memory is tight, reduce Celery workers
3. **Cache more**: Increase cache TTL to reduce Redis commands

---

## 🐛 Common Issues

### Issue: Redis connection failed
**Fix**: Check Upstash dashboard, verify Redis URLs, ensure correct password

### Issue: Database connection failed
**Fix**: Verify DATABASE_URL format (must be `postgresql://` not `postgres://`)

### Issue: Celery workers not running
**Fix**: Check logs for errors, verify Redis connection, reduce concurrency if OOM

### Issue: CORS errors
**Fix**: Set `CORS_ORIGINS` to exact frontend URL (with https://)

See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md#troubleshooting) for detailed troubleshooting.

---

## 💰 Cost Breakdown

| Service | Provider | Plan | Cost |
|---------|----------|------|------|
| Web Service (Flask + Celery) | Render | Free | $0 |
| PostgreSQL Database | Neon | Free | $0 |
| Redis | Upstash | Free | $0 |
| **Total** | | | **$0/month** |

Perfect for:
- ✅ Development
- ✅ Testing
- ✅ MVP/Demo
- ✅ Small-scale production

---

## 🎓 What We Fixed

Your app was **NOT deployment-ready**. Here's what we added:

### Before:
- ❌ No deployment configuration
- ❌ Needed 5 separate terminals locally
- ❌ No production environment setup
- ❌ Insecure secret keys
- ❌ Redis not configured for cloud

### After:
- ✅ Single-command deployment
- ✅ All services in one container
- ✅ Production-ready configuration
- ✅ Security validations
- ✅ Cloud Redis support (Upstash)
- ✅ Comprehensive documentation

---

## 📚 Documentation

- **[DEPLOYMENT_CHECKLIST.md](DEPLOYMENT_CHECKLIST.md)** - 30-minute quick start ⚡
- **[DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)** - Complete guide 📖
- **[.env.production.example](.env.production.example)** - Environment template 🔐
- **[render.yaml](render.yaml)** - Service configuration ⚙️

---

## 🆘 Need Help?

1. **Read the guides**: Start with [DEPLOYMENT_CHECKLIST.md](DEPLOYMENT_CHECKLIST.md)
2. **Check health endpoints**: Use `/api/health/*` to diagnose issues
3. **Render logs**: View real-time logs in Render dashboard
4. **Validation script**: Run `python validate_env.py` to check config

---

## 🎉 Next Steps After Deployment

1. **Deploy Frontend**: Deploy your React app on Vercel/Netlify (free)
2. **Update Frontend URL**: Set backend URL in frontend config
3. **Test End-to-End**: Register, login, create posts, verify fact-checking
4. **Monitor**: Set up UptimeRobot for health checks
5. **Scale Up**: Upgrade to paid tier when needed ($7/month)

---

## 🔒 Security Reminders

- ⚠️ **NEVER** commit `.env` file to git
- ⚠️ Change default `SECRET_KEY` and `JWT_SECRET_KEY`
- ⚠️ Set `CORS_ORIGINS` to specific domains (not "*")
- ⚠️ Use environment variables for all secrets
- ⚠️ Review `ProductionConfig` in [config.py](config.py)

---

## 🚀 Ready to Deploy?

1. Choose your path:
   - **Fast**: [DEPLOYMENT_CHECKLIST.md](DEPLOYMENT_CHECKLIST.md) ⚡
   - **Detailed**: [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) 📖

2. Validate environment:
   ```bash
   python validate_env.py
   ```

3. Push to GitHub:
   ```bash
   git add .
   git commit -m "Ready for deployment"
   git push
   ```

4. Go to Render and deploy! 🎉

---

**Good luck with your deployment!** 🚀

Your Flask backend with full Celery support is ready to go live on Render's free tier.
