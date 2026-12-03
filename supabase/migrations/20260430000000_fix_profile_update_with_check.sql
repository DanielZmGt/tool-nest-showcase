-- ==========================================================
-- C1: Privilege escalation fix — profiles UPDATE WITH CHECK
-- ==========================================================
-- Without WITH CHECK, the prior `Users update own profile` policy let any
-- authenticated user call supabase-js directly and self-promote to Admin or
-- modify allowed_tools, bypassing the Zod schema in /api/profile.
-- This migration freezes id, email, role, and allowed_tools for non-admin
-- writes; admins continue to use the service-role key (which bypasses RLS).

CREATE OR REPLACE FUNCTION public.profile_role()
RETURNS public.user_role
LANGUAGE sql
STABLE SECURITY DEFINER
SET search_path = public
AS $$
  SELECT role FROM public.profiles WHERE id = (SELECT auth.uid());
$$;

CREATE OR REPLACE FUNCTION public.profile_email()
RETURNS text
LANGUAGE sql
STABLE SECURITY DEFINER
SET search_path = public
AS $$
  SELECT email FROM public.profiles WHERE id = (SELECT auth.uid());
$$;

CREATE OR REPLACE FUNCTION public.profile_allowed_tools()
RETURNS text[]
LANGUAGE sql
STABLE SECURITY DEFINER
SET search_path = public
AS $$
  SELECT allowed_tools FROM public.profiles WHERE id = (SELECT auth.uid());
$$;

DROP POLICY IF EXISTS "Users update own profile" ON public.profiles;
CREATE POLICY "Users update own profile" ON public.profiles
  FOR UPDATE
  USING ((SELECT auth.uid()) = id)
  WITH CHECK (
    id = (SELECT auth.uid())
    AND email = public.profile_email()
    AND role = public.profile_role()
    AND allowed_tools IS NOT DISTINCT FROM public.profile_allowed_tools()
  );
