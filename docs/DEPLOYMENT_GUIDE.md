# Render Deployment Guide - DEMN Backend (Free Tier)

This guide will help you deploy your Flask backend on Render's free tier with all 5 processes (Flask + 2 Celery workers + Celery Beat + Redis).

## Table of Contents
1. [Prerequisites](#prerequisites)
2. [Setup External Services](#setup-external-services)
3. [Prepare Your Code](#prepare-your-code)
4. [Deploy to Render](#deploy-to-render)
5. [Verify Deployment](#verify-deployment)
6. [Troubleshooting](#troubleshooting)

---

## Prerequisites

- [x] GitHub account (to connect your repo)
- [x] Render account (free): https://render.com
- [x] Your code pushed to GitHub
- [x] Neon PostgreSQL database (you already have this)

---

## Step 1: Setup External Services

### 1.1 Setup Free Redis (Upstash)

Render's free tier doesn't include Redis, so we'll use **Upstash's free tier** (10,000 commands/day).

1. **Sign up at Upstash**: https://upstash.com
2. **Create a Redis instance**:
   - Click "Create Database"
   - Select a region close to your Render region (Singapore, US-East, etc.)
   - Choose "Free" tier
   - Name it: `demn-redis`
3. **Get your Redis URLs**:
   - After creation, click on your database
   - Copy the connection string (format: `redis://default:password@host:port`)
   - You'll need this for multiple environment variables

**Important**: Upstash Redis supports multiple databases (0-15). We'll use:
- DB 0: Celery broker/backend
- DB 1: Application cache
- DB 2: Processing status (SSE)
- DB 3: Rate limiting

Example URLs:
```
CELERY_BROKER_URL=redis://default:AbC123...@amazing-bass-12345.upstash.io:6379/0
REDIS_URL=redis://default:AbC123...@amazing-bass-12345.upstash.io:6379/1
PROCESSING_STATUS_REDIS_URL=redis://default:AbC123...@amazing-bass-12345.upstash.io:6379/2
RATELIMIT_STORAGE_URL=redis://default:AbC123...@amazing-bass-12345.upstash.io:6379/3
```

### Alternative: Redis Cloud
If you prefer Redis Cloud: https://redis.com/try-free/
- 30MB free tier
- Follow similar steps to get connection URL

---

## Step 2: Prepare Your Code

### 2.1 Generate Production Secret Keys

Run these commands locally to generate secure keys:

```bash
# Generate SECRET_KEY
python -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(32))"

# Generate JWT_SECRET_KEY
python -c "import secrets; print('JWT_SECRET_KEY=' + secrets.token_urlsafe(32))"
```

**Save these keys** - you'll need them in Render environment variables.

### 2.2 Update .gitignore

Ensure your `.gitignore` includes:
```
.env
.env.local
.env.production
*.pyc
__pycache__/
app/static/uploads/
```

### 2.3 Commit Deployment Files

```bash
cd backend
git add render.yaml start.sh .env.production.example DEPLOYMENT_GUIDE.md
git commit -m "Add Render deployment configuration"
git push origin main
```

---

## Step 3: Deploy to Render

### 3.1 Create New Web Service

1. **Login to Render**: https://dashboard.render.com
2. **Click "New +"** → **"Web Service"**
3. **Connect GitHub**:
   - Click "Connect account" if not already connected
   - Select your repository: `DEMN-BACK-FRONT`
4. **Configure Service**:
   - **Name**: `demn-backend` (or your preferred name)
   - **Region**: Singapore (or closest to you)
   - **Branch**: `main`
   - **Root Directory**: `backend`
   - **Runtime**: Python 3
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `bash start.sh`
   - **Plan**: Free

### 3.2 Set Environment Variables

Click **"Advanced"** → **"Add Environment Variable"** and add ALL of these:

#### Flask Configuration
```
FLASK_ENV=production
PORT=10000
```

#### Security Keys (use the ones you generated)
```
SECRET_KEY=<your-generated-secret-key>
JWT_SECRET_KEY=<your-generated-jwt-secret-key>
```

#### Database (your existing Neon PostgreSQL)
```
DATABASE_URL=postgresql://neondb_owner:npg_sESQLPr0JT2k@ep-super-cake-a1fs74mg-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require
```

#### Redis (from Upstash - Step 1.1)
Replace `YOUR_PASSWORD`, `YOUR_HOST`, and `PORT` with your Upstash credentials:
```
REDIS_URL=redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/1
CACHE_REDIS_URL=redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/1
CELERY_BROKER_URL=redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/0
CELERY_RESULT_BACKEND=redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/0
PROCESSING_STATUS_REDIS_URL=redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/2
RATELIMIT_STORAGE_URL=redis://default:YOUR_PASSWORD@YOUR_HOST:PORT/3
```

#### CORS (CRITICAL - Update with your frontend URL)
```
CORS_ORIGINS=https://your-frontend-domain.com
```
**Note**: If you have multiple domains, separate with commas:
```
CORS_ORIGINS=https://domain1.com,https://domain2.com
```

#### Gemini AI
```
GEMINI_API_KEY=AIzaSyB83G5zALrQNar5ZzM05n36J09Ugr4o4qs
GEMINI_MAX_OUTPUT_TOKENS=8192
```

#### Other Configuration
```
ENABLE_FACT_CHECKING=True
FACT_CHECK_TIMEOUT=30
CELERY_RESULT_EXPIRES=3600
LOG_LEVEL=INFO
LOG_FORMAT=json
BETA_USER_COUNT=25
```

### 3.3 Deploy!

1. **Click "Create Web Service"**
2. Render will:
   - Clone your repo
   - Install dependencies
   - Run `start.sh`
   - Start all services (Flask + Celery workers + Beat)
3. **Wait 3-5 minutes** for first deployment

---

## Step 4: Verify Deployment

### 4.1 Check Service Health

Once deployed, your service URL will be: `https://demn-backend.onrender.com`

Test these endpoints:

```bash
# Overall health
curl https://demn-backend.onrender.com/api/health

# Database health
curl https://demn-backend.onrender.com/api/health/database

# Redis health
curl https://demn-backend.onrender.com/api/health/redis

# Celery workers health
curl https://demn-backend.onrender.com/api/health/celery
```

### 4.2 Check Logs

In Render Dashboard:
1. Click on your service
2. Go to "Logs" tab
3. You should see:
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

### 4.3 Test API Endpoints

```bash
# Test registration
curl -X POST https://demn-backend.onrender.com/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username":"test","email":"test@example.com","password":"Test1234!"}'

# Should return: {"message": "Registration successful"}
```

---

## Step 5: Update Frontend

Update your frontend to use the new backend URL:

```javascript
// In your frontend config
const API_BASE_URL = 'https://demn-backend.onrender.com/api';
```

---

## Free Tier Limitations

### Important to Know:

1. **Service Spin Down**:
   - Free tier services **spin down after 15 minutes** of inactivity
   - First request after spin down takes **~30 seconds** to wake up
   - Subsequent requests are fast

2. **Monthly Hours**:
   - 750 hours/month free (enough for 1 service running 24/7)

3. **Memory**:
   - 512MB RAM limit
   - Should be sufficient for your app

4. **Redis Limits (Upstash Free)**:
   - 10,000 commands/day
   - 256MB storage
   - Monitor usage in Upstash dashboard

### Optimization Tips:

1. **Reduce Celery Concurrency** (if needed):
   - Edit `start.sh`:
   ```bash
   # Reduce from 4 to 2 workers
   celery -A celery_app worker -Q fact_checking --concurrency 2
   ```

2. **Increase Cache TTL** (to reduce Redis commands):
   - Edit `config.py`:
   ```python
   CACHE_DEFAULT_TIMEOUT = 600  # 10 minutes
   ```

3. **Keep Service Warm** (optional):
   - Use a service like UptimeRobot to ping `/api/health` every 5 minutes
   - Free at https://uptimerobot.com

---

## Troubleshooting

### Issue: "Redis connection failed"

**Solution**:
1. Check Upstash dashboard - is your Redis instance running?
2. Verify Redis URLs in environment variables
3. Check if you're using the correct password/host
4. Test connection locally:
   ```bash
   python -c "import redis; r = redis.from_url('YOUR_REDIS_URL'); print(r.ping())"
   ```

### Issue: "Database connection failed"

**Solution**:
1. Check Neon dashboard - is your database running?
2. Verify DATABASE_URL format: `postgresql://` not `postgres://`
3. Check if IP is whitelisted (Neon allows all by default)

### Issue: "No Celery workers found"

**Solution**:
1. Check logs in Render dashboard
2. Look for Celery worker startup errors
3. Common causes:
   - Redis not connected
   - Import errors in tasks.py
   - Insufficient memory (reduce concurrency)

### Issue: "CORS errors in frontend"

**Solution**:
1. Verify CORS_ORIGINS is set to your frontend URL
2. Check that frontend is using `https://` not `http://`
3. Must be exact match (no trailing slash difference)
4. For local testing, temporarily add: `http://localhost:3000`

### Issue: "Service keeps crashing"

**Solution**:
1. Check logs for error messages
2. Common causes:
   - Missing environment variables
   - Redis/Database connection issues
   - Import errors
3. Test locally first with production environment:
   ```bash
   export FLASK_ENV=production
   bash start.sh
   ```

### Issue: "Out of memory"

**Solution**:
1. Reduce Celery worker concurrency in `start.sh`
2. Reduce Gunicorn workers (from 2 to 1)
3. Consider upgrading to paid tier ($7/month for 2GB RAM)

---

## Monitoring

### Render Dashboard
- **Metrics**: CPU, Memory, Request count
- **Logs**: Real-time log streaming
- **Events**: Deployment history

### Upstash Dashboard
- **Commands**: Daily command count
- **Storage**: Memory usage
- **Latency**: Response times

### Health Checks
Set up monitoring for:
- `/api/health` - Overall health
- `/api/health/database` - PostgreSQL
- `/api/health/redis` - Redis
- `/api/health/celery` - Background workers

Use UptimeRobot (free) to monitor these endpoints.

---

## Upgrading to Paid Tier

If you need more resources:

### Render Starter Plan ($7/month):
- No spin down
- 2GB RAM
- Better for production

### Render Standard Plan ($25/month):
- 4GB RAM
- Dedicated instance
- Better performance

### Self-Hosted Redis
If Upstash limits are too low, consider:
- Redis Cloud paid plans (from $5/month)
- Render Redis (requires paid plan)

---

## Security Checklist

Before going to production:

- [ ] Changed SECRET_KEY from default
- [ ] Changed JWT_SECRET_KEY from default
- [ ] Set CORS_ORIGINS to specific domains (not "*")
- [ ] Database credentials not in code
- [ ] Gemini API key not in code
- [ ] .env file in .gitignore
- [ ] HTTPS only (Render provides this)
- [ ] Rate limiting enabled (already configured)

---

## Next Steps

1. **Deploy Frontend**: Deploy your React frontend on Vercel/Netlify (free)
2. **Custom Domain**: Add custom domain in Render (free on paid plans)
3. **SSL Certificate**: Auto-provided by Render (free)
4. **Monitoring**: Set up UptimeRobot for health checks
5. **Backups**: Neon provides automatic backups (check their docs)

---

## Support

If you encounter issues:

1. Check Render docs: https://render.com/docs
2. Check Upstash docs: https://docs.upstash.com
3. Review Flask logs in Render dashboard
4. Check Celery worker logs for background job errors

---

## Cost Summary (Free Tier)

| Service | Provider | Cost | Limits |
|---------|----------|------|--------|
| Web Service | Render | FREE | 750hrs/month, 512MB RAM, spin down after 15min |
| PostgreSQL | Neon | FREE | 512MB storage, 1 database |
| Redis | Upstash | FREE | 10K commands/day, 256MB storage |
| **Total** | | **$0/month** | Good for development/small projects |

---

**You're all set!** 🚀

Your Flask backend with Celery workers is now deployed on Render for free.
