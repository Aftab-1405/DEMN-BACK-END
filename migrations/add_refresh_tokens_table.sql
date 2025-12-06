-- Migration: Add refresh_tokens table for secure token refresh mechanism
-- Date: 2024-12-XX
-- Purpose: Enable refresh token mechanism for improved security and user experience
-- Database: PostgreSQL (Neon)

-- Create refresh_tokens table
CREATE TABLE IF NOT EXISTS refresh_tokens (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL,
    token VARCHAR(255) NOT NULL UNIQUE,
    expires_at TIMESTAMP NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMP NULL,
    device_info VARCHAR(255) NULL,
    ip_address VARCHAR(45) NULL,  -- Supports IPv4 and IPv6
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- Create indexes for efficient queries
CREATE INDEX IF NOT EXISTS idx_refresh_token_user ON refresh_tokens(user_id);
CREATE INDEX IF NOT EXISTS idx_refresh_token_expires ON refresh_tokens(expires_at);
CREATE INDEX IF NOT EXISTS idx_refresh_token_token ON refresh_tokens(token);

-- Note: For PostgreSQL, use SERIAL instead of AUTOINCREMENT
-- Note: This table enables:
--   - Token revocation on logout
--   - Device/session tracking
--   - Security audit trail
--   - Automatic cleanup of expired tokens

