/**
 * Helpers for forwarding upstream worker responses without leaking internals
 * (stack traces, server paths) or allowing header injection through filenames.
 */

const GENERIC_ERROR_MAX_LENGTH = 200;

// Built from explicit escape sequences so editors/transports don't strip the
// literal control characters. C0 = U+0000..U+001F, DEL = U+007F.
const CONTROL_CHARS = new RegExp('[\\u0000-\\u001F\\u007F]', 'g');
const NON_PRINTABLE_ASCII = new RegExp('[^\\u0020-\\u007E]', 'g');

/**
 * Extracts a user-safe message from an upstream JSON error body.
 *
 * Only forwards detail/error strings that look like validation messages —
 * short, no tracebacks, no filesystem paths. Everything else collapses to
 * the fallback so we don't leak server internals to the client.
 */
export function safeUpstreamError(errorText: string, fallback: string): string {
  try {
    const parsed = JSON.parse(errorText);
    const raw = parsed?.detail ?? parsed?.error ?? '';
    if (isUserFacingMessage(raw)) {
      return raw;
    }
  } catch {
    // Not JSON — fall through.
  }
  return fallback;
}

/**
 * Same filter as {@link safeUpstreamError} but for in-process thrown errors —
 * forwards `err.message` only when it looks like a validation message.
 */
export function safeErrorMessage(err: unknown, fallback: string): string {
  const message = err instanceof Error ? err.message : typeof err === 'string' ? err : '';
  return isUserFacingMessage(message) ? message : fallback;
}

function isUserFacingMessage(raw: unknown): raw is string {
  return (
    typeof raw === 'string' &&
    raw.length > 0 &&
    raw.length < GENERIC_ERROR_MAX_LENGTH &&
    !raw.includes('Traceback') &&
    !raw.includes('/') &&
    !raw.includes('\\')
  );
}

/**
 * Builds a Content-Disposition header that's safe against header injection.
 *
 * - Strips CR/LF/NUL/control characters that could split or smuggle headers.
 * - Replaces double-quote and backslash in the ASCII fallback so the quoted
 *   filename can't be broken out of.
 * - Adds RFC 5987 filename*=UTF-8'' encoding when the input contains
 *   non-ASCII so modern browsers still see the original name.
 */
export function buildContentDisposition(
  rawFilename: string,
  type: 'attachment' | 'inline' = 'attachment',
): string {
  const stripped = rawFilename.replace(CONTROL_CHARS, '');

  const asciiFallback =
    stripped.replace(NON_PRINTABLE_ASCII, '_').replace(/["\\]/g, '_') || 'download';

  const needsExtended = stripped !== asciiFallback;
  const base = `${type}; filename="${asciiFallback}"`;

  if (!needsExtended) {
    return base;
  }
  return `${base}; filename*=UTF-8''${encodeURIComponent(stripped)}`;
}
