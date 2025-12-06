# File Validation Flow - Max Size & Extension Checks

## Overview
This document explains the complete flow of file size limits and extension validation for image and video uploads in the backend.

---

## 🏗️ Architecture: Single Source of Truth

### 1️⃣ **Configuration Layer** (`config.py`)
**Location:** Root `config.py`

**Defines (Single Source of Truth):**
```python
# Image Configuration
MAX_IMAGE_UPLOAD_MB = 5  # Maximum image size in MB
ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}

# Video Configuration  
MAX_VIDEO_UPLOAD_MB = 20  # Maximum video size in MB
ALLOWED_VIDEO_EXTENSIONS = {'mp4', 'mov', 'avi', 'webm'}

# Flask Global Limit (acts as first line of defense)
MAX_CONTENT_LENGTH = 20 * 1024 * 1024  # 20MB (matches MAX_VIDEO_UPLOAD_MB)
```

**Purpose:**
- Central configuration for all file validation rules
- Used by Flask's built-in `MAX_CONTENT_LENGTH` as first defense
- Accessed by validation functions and routes

---

### 2️⃣ **Validation Layer** (`app/utils/file_validation.py`)

**Helper Functions:**

#### `validate_file_size(file_storage, max_mb: int) -> Tuple[bool, float]`
- **Purpose:** Checks if file size is within limit
- **How:** Reads file stream to end, calculates size in MB
- **Returns:** `(is_valid: bool, size_mb: float)`
- **Note:** Restores stream position after reading (doesn't consume the stream)

#### `is_valid_image_file(file_storage) -> bool`
- **Purpose:** Validates image using **magic bytes** (file content, not extension)
- **How:**
  1. Reads first 512 bytes of file
  2. Uses `imghdr.what()` to detect actual image type
  3. Normalizes types (e.g., 'jpeg' → 'jpg')
  4. Cross-checks against `ALLOWED_IMAGE_EXTENSIONS` from config
- **Security:** Prevents disguised binaries with fake image extensions

#### `is_valid_video_file(file_storage) -> bool`
- **Purpose:** Validates video using **magic bytes** (file content, not extension)
- **How:**
  1. Reads first 32 bytes of file
  2. Checks for video file signatures:
     - **MP4:** `ftyp` box at offset 4, checks for 'mp4', 'iso2', 'avc1', 'isom'
     - **MOV:** `ftyp` box with 'qt  ' brand
     - **AVI:** `RIFF` header followed by `AVI `
     - **WebM:** Starts with `\x1a\x45\xdf\xa3`
  3. Cross-checks against `ALLOWED_VIDEO_EXTENSIONS` from config
- **Security:** Prevents disguised binaries with fake video extensions

**Config Access:**
- Uses lazy import (`_get_config()`) to avoid circular dependencies
- Fetches `ALLOWED_IMAGE_EXTENSIONS`, `ALLOWED_VIDEO_EXTENSIONS` from Flask's `current_app.config`

---

### 3️⃣ **Route Layer** (Upload Endpoints)

#### **A. Pre-Processing Upload** (`app/routes/uploads.py`)
**Endpoint:** `POST /uploads/pre-process`

**Flow:**
```
1. Receive file + content_type ('image' or 'video')
   ↓
2. Get allowed extensions from config based on content_type
   ↓
3. Extension Check: allowed_file(filename, allowed_extensions)
   ↓
4. Get max size from config (MAX_IMAGE_UPLOAD_MB or MAX_VIDEO_UPLOAD_MB)
   ↓
5. Size Check: validate_file_size(file, limit_mb)
   ↓
6. Magic Bytes Check: 
   - Image → is_valid_image_file(file)
   - Video → is_valid_video_file(file)
   ↓
7. Save to temp folder → Start background processing
```

**Code Example:**
```python
# Get extensions from config
allowed_exts = (
    current_app.config['ALLOWED_IMAGE_EXTENSIONS'] 
    if content_type == 'image' 
    else current_app.config['ALLOWED_VIDEO_EXTENSIONS']
)

# Extension validation
if not allowed_file(file.filename, allowed_exts):
    return jsonify({'error': f'Invalid file type for {content_type}'}), 400

# Get size limit from config
limit_mb = (
    current_app.config['MAX_IMAGE_UPLOAD_MB'] 
    if content_type == 'image' 
    else current_app.config['MAX_VIDEO_UPLOAD_MB']
)

# Size validation
is_valid_size, size_mb = validate_file_size(file, limit_mb)
if not is_valid_size:
    return jsonify({'error': f'{content_type.capitalize()} exceeds maximum size of {limit_mb}MB'}), 413

# Magic bytes validation
if content_type == 'image':
    if not is_valid_image_file(file):
        return jsonify({'error': 'Invalid image file. File content does not match image format'}), 400
elif content_type == 'video':
    if not is_valid_video_file(file):
        return jsonify({'error': 'Invalid video file. File content does not match video format'}), 400
```

---

#### **B. Post Creation** (`app/routes/posts.py`)
**Endpoint:** `POST /api/posts`

**Flow:**
```
1. Receive image file
   ↓
2. Get MAX_IMAGE_UPLOAD_MB from config
   ↓
3. Get ALLOWED_IMAGE_EXTENSIONS from config
   ↓
4. Extension Check: allowed_file(filename, allowed_extensions)
   ↓
5. Size Check: validate_file_size(file, max_image_mb)
   ↓
6. Magic Bytes Check: is_valid_image_file(file)
   ↓
7. Save to images folder → Create post
```

**Code Example:**
```python
# Use config as single source of truth
max_image_mb = current_app.config['MAX_IMAGE_UPLOAD_MB']
allowed_exts = current_app.config['ALLOWED_IMAGE_EXTENSIONS']

# Extension validation
if not allowed_file(file.filename, allowed_exts):
    return jsonify({'error': 'Invalid file type'}), 400

# Size validation
is_valid_size, size_mb = validate_file_size(file, max_image_mb)
if not is_valid_size:
    return jsonify({'error': f'Image exceeds maximum size of {max_image_mb}MB'}), 413

# Magic bytes validation
if not is_valid_image_file(file):
    return jsonify({'error': 'Invalid image file. File content does not match image format'}), 400
```

---

#### **C. Reel Creation** (`app/routes/reels.py`)
**Endpoint:** `POST /api/reels`

**Flow:**
```
1. Receive video file
   ↓
2. Get MAX_VIDEO_UPLOAD_MB from config
   ↓
3. Get ALLOWED_VIDEO_EXTENSIONS from config
   ↓
4. Extension Check: allowed_file(filename, allowed_extensions)
   ↓
5. Size Check: validate_file_size(file, max_video_mb)
   ↓
6. Magic Bytes Check: is_valid_video_file(file)
   ↓
7. Save to videos folder → Create reel
```

**Code Example:**
```python
# Use config as single source of truth
max_video_mb = current_app.config['MAX_VIDEO_UPLOAD_MB']
allowed_exts = current_app.config['ALLOWED_VIDEO_EXTENSIONS']

# Extension validation
if not allowed_file(file.filename, allowed_exts):
    return jsonify({'error': 'Invalid file type'}), 400

# Size validation
is_valid_size, size_mb = validate_file_size(file, max_video_mb)
if not is_valid_size:
    return jsonify({'error': f'Video exceeds maximum size of {max_video_mb}MB'}), 413

# Magic bytes validation
if not is_valid_video_file(file):
    return jsonify({'error': 'Invalid video file. File content does not match video format'}), 400
```

---

#### **D. Profile Picture Upload** (`app/routes/users.py`)
**Endpoint:** `POST /users/profile-picture`

**Flow:**
```
1. Receive image file
   ↓
2. Extension Check: allowed_file(filename, ALLOWED_IMAGE_EXTENSIONS from config)
   ↓
3. Magic Bytes Check: is_valid_image_file(file)
   ↓
4. Get MAX_IMAGE_UPLOAD_MB from config
   ↓
5. Size Check: validate_file_size(file, max_image_mb)
   ↓
6. Save to profiles folder → Update user profile
```

**Code Example:**
```python
# Extension validation using config
if not allowed_file(file.filename, current_app.config['ALLOWED_IMAGE_EXTENSIONS']):
    return jsonify({'error': 'Invalid file type'}), 400

# Magic bytes validation
if not is_valid_image_file(file):
    return jsonify({'error': 'Invalid image file. File content does not match image format'}), 400

# Size validation using config
max_image_mb = current_app.config['MAX_IMAGE_UPLOAD_MB']
is_valid_size, size_mb = validate_file_size(file, max_image_mb)
if not is_valid_size:
    return jsonify({'error': f'File size exceeds {max_image_mb}MB limit'}), 400
```

---

## 🔒 Security Layers

### Layer 1: Flask Global Limit
- **Config:** `MAX_CONTENT_LENGTH = 20MB`
- **Purpose:** Flask automatically rejects requests larger than this before they reach route handlers
- **Protection:** Prevents oversized uploads from consuming server resources

### Layer 2: Extension Validation
- **Method:** Checks file extension against allowed list
- **Where:** All upload routes use `allowed_file(filename, allowed_extensions)`
- **Protection:** Blocks obviously invalid file types early

### Layer 3: Size Validation
- **Method:** `validate_file_size()` reads stream and calculates size
- **Where:** All upload routes after extension check
- **Protection:** Enforces specific limits per content type (5MB images, 20MB videos)

### Layer 4: Magic Bytes Validation
- **Method:** `is_valid_image_file()` / `is_valid_video_file()` reads file content
- **Where:** All upload routes after size check
- **Protection:** **Critical security** - Prevents malicious files disguised with fake extensions (e.g., `malware.exe` renamed to `image.jpg`)

---

## 📊 Validation Order (All Routes)

```
1. Flask MAX_CONTENT_LENGTH (20MB global limit)
   ↓ [If passed]
2. Extension Check (allowed_file)
   ↓ [If passed]
3. Size Check (validate_file_size)
   ↓ [If passed]
4. Magic Bytes Check (is_valid_image_file / is_valid_video_file)
   ↓ [If passed]
5. File Saved & Processed
```

---

## 🔄 Single Source of Truth Pattern

### Configuration (`config.py`)
```python
MAX_IMAGE_UPLOAD_MB = 5
MAX_VIDEO_UPLOAD_MB = 20
ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
ALLOWED_VIDEO_EXTENSIONS = {'mp4', 'mov', 'avi', 'webm'}
```

### Validation Functions (`file_validation.py`)
```python
# Functions read from config dynamically
config = _get_config()
allowed_types = config.get('ALLOWED_IMAGE_EXTENSIONS', {...})
max_mb = config.get('MAX_IMAGE_UPLOAD_MB', 5)
```

### Routes (All upload endpoints)
```python
# Routes read directly from config
max_image_mb = current_app.config['MAX_IMAGE_UPLOAD_MB']
allowed_exts = current_app.config['ALLOWED_IMAGE_EXTENSIONS']
```

**Benefits:**
- ✅ Change limits/extensions in ONE place (`config.py`)
- ✅ All validation functions automatically use new values
- ✅ All routes automatically use new values
- ✅ No scattered constants across codebase

---

## 📝 Summary

1. **Config (`config.py`)** → Defines all limits and allowed types (SINGLE SOURCE)
2. **Validation (`file_validation.py`)** → Provides reusable validation functions that read from config
3. **Routes** → Use config values directly and call validation functions
4. **Security** → Multi-layer validation: Flask limit → Extension → Size → Magic bytes

**Key Principle:** All file validation logic reads from `config.py` as the single source of truth, ensuring consistency across the entire application.

