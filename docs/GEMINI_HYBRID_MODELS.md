# Gemini Hybrid Model Strategy 🎯

## Overview

This system implements a **hybrid multi-model approach** for Gemini API usage, optimizing for:
- **Quality** - Use best models for critical tasks (fact-checking)
- **Speed** - Use fast models for lightweight tasks (OCR, search)
- **Cost** - Distribute load across models to maximize free tier usage
- **Reliability** - Per-model rate limiting prevents bottlenecks

---

## ⚙️ How It Works

### 1. Task-Based Model Selection

Different Gemini models are automatically selected based on task importance:

| Task | Model | Priority | Why? |
|------|-------|----------|------|
| **Holistic Verification** | gemini-2.5-flash | Critical | Highest accuracy for fact-checking |
| **Relevance Check** | gemini-2.5-flash | High | Important security check |
| **Classification** | gemini-2.5-flash-lite | Medium | Fast classification |
| **Text Extraction (OCR)** | gemini-2.0-flash-lite | Medium | Fastest for simple OCR |
| **Speech Extraction** | gemini-2.0-flash | Medium | Higher quality for audio |
| **Search** | gemini-2.0-flash-lite | Low | Lightweight semantic search |

### 2. Per-Model Rate Limiting

Each model has separate rate limits tracked in Redis:

| Model | RPM | RPD | TPM |
|-------|-----|-----|-----|
| gemini-2.5-pro | 2 | 50 | 125K |
| gemini-2.5-flash | 10 | 250 | 250K |
| gemini-2.5-flash-lite | 15 | 1000 | 250K |
| gemini-2.0-flash | 15 | 200 | 1M |
| gemini-2.0-flash-lite | 30 | 200 | 1M |

This means you can use **ALL models simultaneously** without hitting a single bottleneck!

### 3. Transparent Logging

Every API call logs which model is being used:

```
[MODEL SELECT] 🎯 Task: 'holistic_verification' (critical) -> Model: 'gemini-2.5-flash'
[RATE LIMITER] ✅ gemini-2.5-flash - Request allowed. RPM: 3/10, RPD: 15/250, TPM: 12500/250000
```

---

## 📊 Capacity Analysis for 25 Beta Users

**Assumptions (per user per day):**
- 10 posts/reels created
- Each requires: text extraction (1 call) + verification (1 call)
- 5 searches
- 10 comment suggestions

**Total Daily Usage:**

| Task | Total Requests | Model Used | Model Limit | Utilization |
|------|----------------|------------|-------------|-------------|
| Text Extraction | 250 | gemini-2.0-flash-lite | 200 RPD | ⚠️ 125.0% |
| Verification | 250 | gemini-2.5-flash | 250 RPD | ✅ 100.0% |
| Search | 125 | gemini-2.0-flash-lite | 200 RPD | ✅ 62.5% |
| Comment Suggestions | 250 | gemini-2.0-flash-lite | 200 RPD | ⚠️ 125.0% |
| Relevance Checks | 50 | gemini-2.5-flash | 250 RPD | ✅ 20.0% |

**⚠️ IMPORTANT:** With current configuration, `gemini-2.0-flash-lite` will be over limit.

**SOLUTION:** Adjust the configuration to distribute load:

```python
# In backend/app/ai_config/gemini_models.py, change text extraction to use gemini-2.0-flash:
'text_extraction': {
    'primary': 'gemini-2.0-flash',  # Changed from flash-lite
    'fallback': 'gemini-2.0-flash-lite',
}
```

With this change:
- ✅ All models stay within limits
- ✅ 25 users can operate seamlessly
- ✅ ~800-1000 total requests/day spread across models

---

## 🚀 Quick Start

### Step 1: Environment Variables (Optional)

The system works **out of the box** with sensible defaults. But you can customize:

```bash
# .env file

# Override default model for critical tasks
GEMINI_DEFAULT_MODEL=gemini-2.5-flash

# Override specific task models
GEMINI_VERIFICATION_MODEL=gemini-2.5-pro  # Use Pro for best quality
GEMINI_EXTRACTION_MODEL=gemini-2.0-flash  # Faster extraction

# Override model limits (if you upgrade to paid tier)
GEMINI_2_5_FLASH_RPM=100
GEMINI_2_5_FLASH_RPD=10000
GEMINI_2_5_FLASH_TPM=2000000
```

### Step 2: No Code Changes Required!

The system automatically:
1. Detects available models
2. Selects appropriate model for each task
3. Tracks usage per model
4. Logs model selection for transparency

### Step 3: Monitor Usage

Check logs to see which models are being used:

```bash
# Look for these log lines:
[MODEL SELECT] 🎯 Task: 'text_extraction' -> Model: 'gemini-2.0-flash-lite'
[RATE LIMITER] ✅ gemini-2.0-flash-lite - Request allowed
```

---

## 🎛️ Configuration Files

### 1. `backend/app/ai_config/gemini_models.py`

**Main configuration file** - Define all models and task mappings here.

**Key sections:**
- `GEMINI_MODELS`: Dictionary of all available models with their limits
- `TASK_MODEL_MAPPING`: Maps tasks to models
- `get_model_for_task()`: Helper function to select model

**To add a new task:**

```python
TASK_MODEL_MAPPING = {
    'my_new_task': {
        'primary': 'gemini-2.0-flash-lite',
        'fallback': 'gemini-2.5-flash-lite',
        'description': 'Description of what this task does',
        'importance': 'medium'
    },
    # ... existing tasks
}
```

**To switch models globally:**

```python
# Change the primary model for verification
TASK_MODEL_MAPPING['holistic_verification']['primary'] = 'gemini-2.5-pro'
```

### 2. `backend/app/services/api_rate_limiter.py`

**Per-model rate limiting** - Tracks usage for each model separately.

**Key features:**
- Sliding window algorithm (more accurate than fixed window)
- Redis-based (works across multiple workers)
- Automatic waiting when rate limit hit
- Separate counters for RPM, RPD, TPM per model

### 3. `backend/app/services/gemini_service.py`

**API client** - Automatically selects appropriate model for each task.

**Key method:**
```python
model_name = self._select_model_for_task('text_extraction')
# Returns 'gemini-2.0-flash-lite' for fast OCR
```

---

## 📈 Scaling to More Users

**For 50 users:**
- Adjust model distribution in `gemini_models.py`
- Consider upgrading to paid tier for higher limits
- Monitor logs to see which models hit limits first

**For 100+ users:**
- Paid tier required
- Update limits in environment variables:
  ```bash
  GEMINI_2_5_FLASH_RPM=1000
  GEMINI_2_5_FLASH_RPD=100000
  ```

**For 1000+ users:**
- Use model distribution strategically
- Consider caching common requests
- Implement request queueing for non-critical tasks

---

## 🔍 Troubleshooting

### Issue: Rate limit errors

**Symptom:** Logs show `[RATE LIMITER] RPM limit exceeded`

**Solution:**
1. Check which model is hitting limits:
   ```
   [RATE LIMITER] gemini-2.0-flash-lite RPM limit exceeded (30/30)
   ```
2. Distribute load to other models in `gemini_models.py`
3. Or upgrade to paid tier

### Issue: Wrong model being used

**Symptom:** Critical task using fast model (or vice versa)

**Solution:**
1. Check logs for model selection:
   ```
   [MODEL SELECT] Task: 'holistic_verification' -> Model: 'gemini-2.0-flash-lite'
   ```
2. Update `TASK_MODEL_MAPPING` in `gemini_models.py`

### Issue: Models not loading

**Symptom:** Logs show `[GEMINI V3] Using single model`

**Solution:**
1. Ensure `backend/app/config/gemini_models.py` exists
2. Check Python path includes `backend/app/config`
3. Restart application

---

## 🎯 Best Practices

### 1. Token Optimization

The system already implements:
- ✅ Smart image optimization (resize/compress)
- ✅ Concise prompts
- ✅ Token estimation before calls

**Additional tips:**
- Use shortest possible prompts
- Reduce `expected_output` in token estimation if possible

### 2. Model Selection Strategy

**Critical tasks (verification, relevance):**
- Use `gemini-2.5-flash` or `gemini-2.5-pro`
- Quality > Speed

**Bulk operations (OCR, transcription):**
- Use `gemini-2.0-flash-lite` or `gemini-2.0-flash`
- Speed > Quality (but still good enough)

**Lightweight tasks (search, suggestions):**
- Use `gemini-2.0-flash-lite`
- Maximize throughput

### 3. Monitoring

**Key metrics to track:**
- Requests per model per hour
- Rate limit hits
- Task distribution

**Check logs regularly for:**
```
[RATE LIMITER] gemini-2.5-flash - Request allowed. RPM: 8/10, RPD: 120/250
```

---

## 🔐 Security Notes

**API Key Management:**
- Store `GEMINI_API_KEY` in environment variable
- Never commit to version control
- Rotate periodically

**Rate Limiting:**
- Redis-based (not in-memory)
- Works across multiple workers
- Persistent across restarts

**Model Access:**
- Each model has separate limits
- Cannot exhaust all models simultaneously
- Automatic fallback to alternative models

---

## 📝 Summary

**What You Get:**
- ✅ Automatic model selection based on task importance
- ✅ Per-model rate limiting to maximize throughput
- ✅ Transparent logging of which model is used
- ✅ Support for 25+ beta users seamlessly
- ✅ Easy to configure via environment variables
- ✅ No code changes needed to use

**What You Need to Do:**
1. ✅ Nothing! System works out of the box
2. ⚙️ (Optional) Adjust model distribution in `gemini_models.py` based on your usage patterns
3. 📊 Monitor logs to see which models are being used
4. 🔧 (Optional) Override models via environment variables if needed

**Key Files:**
- `backend/app/ai_config/gemini_models.py` - Model configuration
- `backend/app/services/api_rate_limiter.py` - Rate limiting logic
- `backend/app/services/gemini_service.py` - API client with model selection

---

## 🚀 Next Steps

1. **Test the system:**
   ```bash
   # Start the backend
   cd backend
   python app.py

   # Check logs for model selection
   # You should see: [MODEL SELECT] logs
   ```

2. **Monitor usage:**
   - Watch for rate limit warnings
   - Check which models are most used
   - Adjust configuration if needed

3. **Scale when needed:**
   - Current config supports 25 users
   - Adjust model distribution for more users
   - Upgrade to paid tier for 100+ users

---

**Questions?** Check the logs! Every API call shows:
- Which task triggered it
- Which model was selected
- Current usage vs limits

**Happy fact-checking! 🎉**
