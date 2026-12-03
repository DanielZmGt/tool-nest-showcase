import { NextRequest, NextResponse } from 'next/server';
import { SignJWT } from 'jose';
import { authorizeTool } from '@/lib/tool-auth';
import { logToolUsage } from '@/lib/tool-usage';
import { env } from '@/lib/env';

/**
 * DIRECT UPLOAD TOKEN — shared endpoint for tools that bypass Vercel's
 * 4.5 MB function payload limit by uploading directly to the Railway worker.
 *
 * Query params:
 *   toolId   — tool permission key (e.g. 't_pdf_consolidator')
 *   endpoint — worker path (e.g. '/process-pdf-consolidator')
 *
 * Returns { workerUrl, token } on success.
 *
 * The token is a short-lived JWT (5 min) signed with the shared secret.
 * The Python worker MUST verify this JWT instead of comparing a raw key.
 * If the worker has not yet been updated to verify JWTs, it should accept
 * the token in the X-Internal-Secret header and validate it as a JWT first,
 * falling back to raw-key comparison for backwards compatibility.
 */

const ALLOWED_ENDPOINTS: Record<string, string> = {
  't_excel_consolidator': '/process-multi',
  't_pdf_consolidator': '/process-pdf-consolidator',
  't_uuid_finder': '/process-generic',
  't_uuid_consolidator': '/process-generic',
  't_strip_formulas': '/process-generic',
  't_iva_import_generator': '/process-generic',
  't_bank_tagger': '/process',
  't_sat_extractor': '/extract',
};

/** Shared secret used by both this app and the Python worker. */
function getWorkerSecret(): Uint8Array {
  const secret = env.SHARED_SECRET_KEY || env.PYTHON_WORKER_API_KEY;
  return new TextEncoder().encode(secret);
}

export async function GET(request: NextRequest) {
  const toolId = request.nextUrl.searchParams.get('toolId');
  const endpoint = request.nextUrl.searchParams.get('endpoint');

  if (!toolId || !endpoint) {
    return NextResponse.json(
      { error: 'Missing toolId or endpoint query parameter.' },
      { status: 400 }
    );
  }

  // Only allow known tool/endpoint combinations
  if (ALLOWED_ENDPOINTS[toolId] !== endpoint) {
    return NextResponse.json(
      { error: 'Invalid tool or endpoint.' },
      { status: 400 }
    );
  }

  const { authorized, error: authError } = await authorizeTool(toolId);

  if (!authorized) {
    return NextResponse.json(
      { error: authError || 'Forbidden: Access denied.' },
      { status: authError?.includes('Unauthorized') ? 401 : 403 }
    );
  }

  // Log usage (fire-and-forget)
  logToolUsage(toolId).catch(() => {});

  // Issue a short-lived JWT scoped to this tool + endpoint
  const token = await new SignJWT({ toolId, endpoint })
    .setProtectedHeader({ alg: 'HS256' })
    .setIssuedAt()
    .setExpirationTime('5m')
    .sign(getWorkerSecret());

  return NextResponse.json({
    workerUrl: `${env.TOOL_WORKER_URL.replace(/\/$/, '')}${endpoint}`,
    token,
  });
}
