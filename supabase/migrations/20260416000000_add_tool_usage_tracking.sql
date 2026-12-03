-- ==========================================================
-- Tool Usage Tracking
-- ==========================================================
-- Lightweight log of every tool invocation per user.
-- Used to power profile stats and admin analytics.

CREATE TABLE IF NOT EXISTS public.tool_usage (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  user_id UUID REFERENCES auth.users(id) ON DELETE CASCADE NOT NULL,
  tool_id TEXT REFERENCES public.tools(id) ON DELETE CASCADE NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT TIMEZONE('utc'::text, NOW()) NOT NULL
);

-- Index for fast per-user queries (profile stats)
CREATE INDEX IF NOT EXISTS idx_tool_usage_user_id ON public.tool_usage(user_id);

-- Index for fast per-tool queries (admin analytics)
CREATE INDEX IF NOT EXISTS idx_tool_usage_tool_id ON public.tool_usage(tool_id);

-- RLS: users can read their own usage, admins can read all
ALTER TABLE public.tool_usage ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Users can view own usage"
  ON public.tool_usage FOR SELECT
  USING (auth.uid() = user_id);

CREATE POLICY "Admins can view all usage"
  ON public.tool_usage FOR SELECT
  USING (
    EXISTS (
      SELECT 1 FROM public.profiles
      WHERE profiles.id = auth.uid() AND profiles.role = 'Admin'
    )
  );

-- Insert policy: authenticated users can log their own usage
CREATE POLICY "Users can log own usage"
  ON public.tool_usage FOR INSERT
  WITH CHECK (auth.uid() = user_id);
