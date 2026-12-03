import { type NextRequest, NextResponse } from "next/server";
import { updateSession } from "@/utils/supabase/middleware";
import { env } from "@/lib/env";

function buildCsp(isDev: boolean): string {
  const connectSrc = [
    "'self'",
    "https://*.supabase.co",
    "wss://*.supabase.co",
    env.TOOL_WORKER_URL,
  ]
    .filter(Boolean)
    .join(" ");

  // Pages are prerendered (ISR/static) so per-request nonces cannot be embedded
  // in the HTML. Using 'unsafe-inline' for script-src lets Next.js hydration
  // scripts run. External scripts are still restricted to 'self' and the
  // analytics domain. All other directives remain strict.
  const scriptSrc = isDev
    ? `'self' 'unsafe-inline' 'unsafe-eval' https://va.vercel-scripts.com`
    : `'self' 'unsafe-inline' https://va.vercel-scripts.com`;

  return [
    "default-src 'self'",
    `script-src ${scriptSrc}`,
    `style-src 'self' 'unsafe-inline'`,
    "img-src 'self' data: https://*.supabase.co https://raw.githubusercontent.com",
    "font-src 'self'",
    `connect-src ${connectSrc}`,
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
  ].join("; ");
}

export async function middleware(request: NextRequest) {
  const isDev = process.env.NODE_ENV === "development";
  const csp = buildCsp(isDev);

  // Run Supabase session update (handles cookie refresh and auth redirects).
  const supabaseResponse = await updateSession(request);

  // Honor redirects from the auth guard (e.g. unauthenticated → /login,
  // non-admin → /dashboard). Still attach CSP so redirect responses are hardened.
  if (supabaseResponse.status >= 300 && supabaseResponse.status < 400) {
    supabaseResponse.headers.set("Content-Security-Policy", csp);
    return supabaseResponse;
  }

  const response = NextResponse.next({ request });

  // Copy Supabase session cookies from the auth response to preserve the session.
  supabaseResponse.cookies.getAll().forEach(({ name, value, ...options }) => {
    response.cookies.set(name, value, options);
  });

  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  matcher: [
    /*
     * Match all request paths except for the ones starting with:
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - favicon.ico (favicon file)
     */
    "/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)",
  ],
};
