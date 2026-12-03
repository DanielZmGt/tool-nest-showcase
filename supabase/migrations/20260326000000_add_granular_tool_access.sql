-- ==========================================================
-- Add granular per-user tool access to profiles
-- ==========================================================
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS allowed_tools TEXT[] DEFAULT NULL;

-- If allowed_tools is NULL, the system falls back to Role-based access.
-- If allowed_tools is an array (even empty), it overrides the role.
