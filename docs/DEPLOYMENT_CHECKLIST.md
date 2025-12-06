# 🚀 Quick Deployment Checklist

Use this checklist to deploy your Flask backend to Render in under 30 minutes.

## ☐ Step 1: Setup Upstash Redis (5 minutes)

1. [ ] Sign up at https://upstash.com
2. [ ] Create a new Redis database (Free tier)
3. [ ] Copy the connection string (format: `redis://default:password@host:port`)
4. [ ] Save it - you'll need it 6 times with different `/db_number` suffixes

**Your Upstash URL**: `redis://default:_______________@_______________.upstash.io:6379`

---

## ☐ Step 2: Generate Secret Keys (2 minutes)

Run these commands locally:

```bash
# Generate SECRET_KEY
python -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(32))"

# Generate JWT_SECRET_KEY
python -c "import secrets; print('JWT_SECRET_KEY=' + secrets.token_urlsafe(32))"
```

3. [ ] Copy and save both keys securely

**Your SECRET_KEY**: `________________________________`
**Your JWT_SECRET_KEY**: `________________________________`

---

## ☐ Step 3: Push Code to GitHub (2 minutes)

```bash
cd backend
git add .
git commit -m "Add Render deployment configuration"
git push origin main
```

4. [ ] Code pushed to GitHub
5. [ ] Verify files exist: `render.yaml`, `start.sh`, `DEPLOYMENT_GUIDE.md`

---

## ☐ Step 4: Create Render Web Service (3 minutes)

1. [ ] Login to https://dashboard.render.com
2. [ ] Click "New +" → "Web Service"
3. [ ] Connect GitHub repository: `DEMN-BACK-FRONT`
4. [ ] Configure:
   - Name: `demn-backend`
   - Region: Singapore
   - Branch: `main`
   - Root Directory: `backend`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `bash start.sh`
   - Plan: **Free**

---

## ☐ Step 5: Set Environment Variables (10 minutes)

Click "Advanced" → Add these environment variables:

### 5.1 Basic Configuration
- [ ] `FLASK_ENV` = `production`
- [ ] `PORT` = `10000`
- [ ] `LOG_LEVEL` = `INFO`
- [ ] `LOG_FORMAT` = `json`

### 5.2 Security (use your generated keys from Step 2)
- [ ] `SECRET_KEY` = `<your-generated-secret-key>`
- [ ] `JWT_SECRET_KEY` = `<your-generated-jwt-secret-key>`

### 5.3 Database (your existing Neon PostgreSQL)
- [ ] `DATABASE_URL` = `postgresql://neondb_owner:npg_sESQLPr0JT2k@ep-super-cake-a1fs74mg-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require`

### 5.4 Redis (from Step 1 - replace placeholders)

Replace `YOUR_PASSWORD`, `YOUR_HOST`, `PORT` with Upstash credentials:

- [ ] `REDIS_URL` = `redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/1`
- [ ] `CACHE_REDIS_URL` = `redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/1`
- [ ] `CELERY_BROKER_URL` = `redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/0`
- [ ] `CELERY_RESULT_BACKEND` = `redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/0`
- [ ] `PROCESSING_STATUS_REDIS_URL` = `redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/2`
- [ ] `RATELIMIT_STORAGE_URL` = `redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/3`

### 5.5 CORS (IMPORTANT - Update with your actual frontend URL)
- [ ] `CORS_ORIGINS` = `https://your-frontend-domain.com`

**Note**: Multiple domains? Use: `https://domain1.com,https://domain2.com`

### 5.6 Gemini AI
- [ ] `GEMINI_API_KEY` = `AIzaSyB83G5zALrQNar5ZzM05n36J09Ugr4o4qs`
- [ ] `GEMINI_MAX_OUTPUT_TOKENS` = `8192`

### 5.7 Other Settings
- [ ] `ENABLE_FACT_CHECKING` = `True`
- [ ] `FACT_CHECK_TIMEOUT` = `30`
- [ ] `CELERY_RESULT_EXPIRES` = `3600`
- [ ] `BETA_USER_COUNT` = `25`

---

## ☐ Step 6: Deploy! (5 minutes)

1. [ ] Click "Create Web Service"
2. [ ] Wait for deployment (3-5 minutes)
3. [ ] Watch logs for success messages

Expected logs:
```
Starting DEMN Backend Services...
Environment variables validated ✓
Redis connected ✓
Database connected ✓
Celery Beat started with PID: ...
Fact checking worker started with PID: ...
Maintenance worker started with PID: ...
Starting Gunicorn (Flask app)...
```

---

## ☐ Step 7: Verify Deployment (3 minutes)

Your service URL: `https://demn-backend.onrender.com`

Test these endpoints:

```bash
# 1. Overall health
curl https://demn-backend.onrender.com/api/health
# Expected: {"status": "ok", "message": "India API is running", "database": "connected"}

# 2. Database health
curl https://demn-backend.onrender.com/api/health/database
# Expected: {"status": "ok", "message": "Database connection successful"}

# 3. Redis health
curl https://demn-backend.onrender.com/api/health/redis
# Expected: {"status": "ok", "message": "Redis is running"}

# 4. Celery workers
curl https://demn-backend.onrender.com/api/health/celery
# Expected: {"status": "ok", "message": "3 Celery workers running"}
```

- [ ] All health checks pass ✓
- [ ] No errors in Render logs ✓

---

## ☐ Step 8: Update Frontend (2 minutes)

Update your frontend configuration:

```javascript
// In your frontend .env or config file
VITE_API_BASE_URL=https://demn-backend.onrender.com/api
# or
REACT_APP_API_BASE_URL=https://demn-backend.onrender.com/api
```

- [ ] Frontend updated with new backend URL
- [ ] CORS_ORIGINS in Render matches your frontend URL

---

## ☐ Step 9: Final Checks (2 minutes)

- [ ] Can register a new user
- [ ] Can login
- [ ] Can create a post
- [ ] Background jobs work (fact-checking)
- [ ] No CORS errors in browser console

---

## 🎉 Deployment Complete!

**Your backend is now live at**: `https://demn-backend.onrender.com`

---

## ⚠️ Important Notes

### Free Tier Limitations:
- ⏱️ **Spin down after 15 minutes** of inactivity
- 🚀 **First request takes ~30 seconds** to wake up
- 💾 **512MB RAM limit**
- 📊 **750 hours/month** (enough for 24/7 operation)

### Upstash Redis Limits:
- 📈 **10,000 commands/day** (monitor in Upstash dashboard)
- 💿 **256MB storage**

### Keep Your Service Warm (Optional):
Use UptimeRobot (free) to ping `/api/health` every 5 minutes:
1. Sign up at https://uptimerobot.com
2. Add monitor: `https://demn-backend.onrender.com/api/health`
3. Check interval: 5 minutes

---

## 🐛 Troubleshooting

### If health checks fail:

1. **Redis connection failed**:
   - [ ] Check Upstash dashboard - is Redis running?
   - [ ] Verify Redis URLs have correct password/host
   - [ ] Test connection locally with Upstash URL

2. **Database connection failed**:
   - [ ] Check Neon dashboard - is database running?
   - [ ] Verify DATABASE_URL format (postgresql:// not postgres://)

3. **Celery workers not found**:
   - [ ] Check Render logs for errors
   - [ ] Look for Redis connection issues
   - [ ] Check if `start.sh` permissions are correct

4. **CORS errors**:
   - [ ] CORS_ORIGINS must match frontend URL exactly
   - [ ] Include protocol: `https://` not `http://`
   - [ ] No trailing slash differences

---

## 📚 Need More Help?

- **Detailed Guide**: See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)
- **Render Docs**: https://render.com/docs
- **Upstash Docs**: https://docs.upstash.com

---

## 💰 Cost Breakdown

| Service | Cost |
|---------|------|
| Render Web Service | **$0** (Free tier) |
| Neon PostgreSQL | **$0** (Free tier) |
| Upstash Redis | **$0** (Free tier) |
| **Total** | **$0/month** |

Perfect for development, testing, and small-scale production!

---

**Estimated Total Time**: 30 minutes ⏱️

Good luck with your deployment! 🚀
