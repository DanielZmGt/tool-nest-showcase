import { createClient } from '@/utils/supabase/server';

/**
 * Checks if the current authenticated user has permission to access a specific tool.
 * Permission is granted if:
 * 1. User is an 'Admin'.
 * 2. User has a profile where allowed_tools includes the toolId (granular override).
 * 3. User's role is in the tool's allowedRoles (role-based fallback).
 *
 * @param {string} toolId - The unique identifier of the tool to authorize.
 * @returns {Promise<{ authorized: boolean; error?: string }>} An object indicating if the user is authorized and an optional error message.
 */
export async function authorizeTool(toolId: string): Promise<{ authorized: boolean; error?: string }> {
  const supabase = await createClient();
  const { data: { user }, error: authError } = await supabase.auth.getUser();

  if (authError || !user) {
    return { authorized: false, error: 'Unauthorized: You must be logged in.' };
  }

  // Fetch user profile to get role and granular tool access
  const { data: profile, error: profileError } = await supabase
    .from('profiles')
    .select('role, allowed_tools')
    .eq('id', user.id)
    .single();

  if (profileError || !profile) {
    return { authorized: false, error: 'Forbidden: User profile not found.' };
  }

  // Admins have access to everything
  if (profile.role === 'Admin') {
    return { authorized: true };
  }

  // Check granular access first.
  // NOTE: An empty array (allowed_tools = []) is intentional — it means "no tools allowed for this user"
  // and does NOT fall back to role-based defaults. Admins must set allowed_tools to null to restore
  // role-based access. This is enforced by the admin UI's "use_granular_access" toggle.
  if (profile.allowed_tools !== null && Array.isArray(profile.allowed_tools)) {
    return { authorized: profile.allowed_tools.includes(toolId) };
  }

  // Fallback to role-based access from the database
  const { data: tool, error: toolError } = await supabase
    .from('tools')
    .select('allowed_roles')
    .eq('id', toolId)
    .single();

  if (toolError || !tool) {
    return { authorized: false, error: 'Tool not found or access restricted.' };
  }

  return { authorized: tool.allowed_roles.includes(profile.role) };
}
