import { NextResponse } from 'next/server';
import { createServerClient } from '@supabase/ssr';
import { cookies } from 'next/headers';
import { checkRateLimit } from '@/lib/rate-limit';
import { auditLog } from '@/lib/audit-log';

const cleanVar = (key: string | undefined) => key?.replace(/[\r\n\t]/gm, "").trim() ?? "";

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const { email: rawEmail, password } = body;

    if (!rawEmail || !password || typeof rawEmail !== 'string') {
      return NextResponse.json({ error: 'Missing credentials' }, { status: 400 });
    }

    // Canonicalize before any keying or auditing — Supabase treats emails as
    // case-insensitive, so a literal-key rate limit can be bypassed by
    // case/whitespace variants (User@x vs user@x). Normalize once, reuse.
    const email = rawEmail.trim().toLowerCase();

    // When XFF is missing, do NOT key on the literal "unknown" — every IP-less
    // request would collapse into the same bucket and lock out legitimate
    // users on a shared email. Drop to email-only in a separate namespace so
    // attackers and victims at least don't share a counter with each other.
    const ip = request.headers.get('x-forwarded-for')?.split(',')[0].trim();
    const rateLimitKey = ip ? `login:ip:${ip}:${email}` : `login:email:${email}`;
    const { allowed, retryAfterSeconds } = checkRateLimit(rateLimitKey);
    if (!allowed) {
      auditLog({ action: 'LOGIN_FAILED', actorId: 'unauthenticated', ip: ip ?? 'unknown', metadata: { email, reason: 'rate_limit' } });
      return NextResponse.json(
        { error: 'Too many login attempts. Please try again later.' },
        { status: 429, headers: { 'Retry-After': String(retryAfterSeconds) } },
      );
    }

    const cookieStore = await cookies();

    // Capture cookies set by Supabase so we can explicitly attach them to the
    // NextResponse. In Next.js 16 the cookies written via cookieStore.set()
    // may not be merged into a separately-constructed NextResponse.json().
    const pendingCookies: Array<{ name: string; value: string; options: Record<string, unknown> }> = [];

    const supabaseUrl = cleanVar(process.env.NEXT_PUBLIC_SUPABASE_URL);
    const supabaseKey = cleanVar(process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY);

    const supabase = createServerClient(
      supabaseUrl!,
      supabaseKey!,
      {
        cookieOptions: {
          secure: process.env.NODE_ENV === 'production',
        },
        cookies: {
          getAll() {
            return cookieStore.getAll();
          },
          setAll(cookiesToSet) {
            try {
              cookiesToSet.forEach(({ name, value, options }) => {
                cookieStore.set(name, value, options);
                pendingCookies.push({ name, value, options });
              });
            } catch {
              // Fallback: capture for explicit response attachment below.
            }
          },
        },
      }
    );

    const { data, error: authError } = await supabase.auth.signInWithPassword({
      email,
      password,
    });

    if (authError || !data.user) {
      auditLog({ action: 'LOGIN_FAILED', actorId: 'unauthenticated', ip: ip ?? 'unknown', metadata: { email, reason: 'invalid_credentials' } });
      return NextResponse.json({ error: 'Invalid credentials' }, { status: 401 });
    }

    // Get user profile/role from Supabase
    const { data: profile, error: profileError } = await supabase
      .from('profiles')
      .select('role, full_name')
      .eq('id', data.user.id)
      .single();

    if (profileError || !profile) {
      auditLog({ action: 'LOGIN_FAILED', actorId: data.user.id, ip: ip ?? 'unknown', metadata: { email, reason: 'profile_fetch_error' } });
      await supabase.auth.signOut();
      return NextResponse.json({ error: 'Internal server error' }, { status: 500 });
    }

    const role = profile.role;
    const name = profile.full_name || data.user.email?.split('@')[0] || 'User';

    auditLog({ action: 'LOGIN_SUCCESS', actorId: data.user.id, ip: ip ?? 'unknown', metadata: { email, role } });

    const response = NextResponse.json({ success: true, user: { name, role } });

    // Explicitly set auth cookies on the response so the browser receives them
    // regardless of how Next.js merges cookieStore headers.
    for (const { name, value, options } of pendingCookies) {
      response.cookies.set(name, value, options);
    }

    return response;

  } catch (error) {
    console.error('Login error:', error);
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 });
  }
}
