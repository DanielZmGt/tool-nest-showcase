import { z } from 'zod';

/**
 * Validated Environment Variables.
 * Prevents the app from starting with invalid config (NIST SSDF PW.5.1).
 *
 * All backend processing (bank tagging, UUID extraction, Excel/PDF consolidation,
 * SAT description extraction, IVA imports) is handled by the same Python worker
 * microservice. In production this is the Railway deployment; in development it's
 * a locally-running instance of the same service (see docker-compose.yml).
 */
const envSchema = z.object({
  NEXT_PUBLIC_SUPABASE_URL: z.string().url({ message: 'Invalid Supabase URL' }),
  NEXT_PUBLIC_SUPABASE_ANON_KEY: z.string().min(1, 'Anon key is required'),
  SUPABASE_SERVICE_ROLE_KEY: z.string().min(1, 'Service role key is required'),
  PYTHON_WORKER_API_KEY: z.string().min(1, 'PYTHON_WORKER_API_KEY is required'),
  /**
   * Legacy shared secret. Some deployments set this instead of (or alongside)
   * PYTHON_WORKER_API_KEY. When present it takes precedence in the
   * X-Internal-Secret header sent to the Python worker.
   */
  SHARED_SECRET_KEY: z.string().min(1).optional(),
  NODE_ENV: z.enum(['development', 'test', 'production']).default('development'),
  /**
   * URL of the Python processing worker (FastAPI). Required in all environments —
   * in dev this should point at a locally-running worker (http://localhost:8080
   * when using the provided docker-compose setup).
   */
  TOOL_WORKER_URL: z.string().url({ message: 'TOOL_WORKER_URL must be a valid URL' }),
  /**
   * Gemini API key for the AI Agent chat router (admin + general user chat).
   */
  GEMINI_API_KEY: z.string().min(1).optional(),
  /**
   * Gemini model identifier. Defaults to gemini-3-flash-preview.
   */
  GEMINI_MODEL: z.string().default('gemini-3-flash-preview'),
  /**
   * Gemini embedding model for the normatives RAG store. Output is forced to
   * 768 dims (see lib/embeddings.ts) to match the `vector(768)` column.
   * NOTE: `text-embedding-004` is NOT served on AI-Studio (AIza…) keys —
   * `gemini-embedding-001` is the working default.
   */
  GEMINI_EMBEDDING_MODEL: z.string().default('gemini-embedding-001'),
  /**
   * Anthropic API key. Used only for Python script generation in the
   * `custom_script` admin tool — Claude produces higher-quality code than
   * the chat-router model. Optional; the script tool returns a friendly
   * error if it isn't set.
   */
  ANTHROPIC_API_KEY: z.string().min(1).optional(),
  /**
   * Anthropic model identifier for `custom_script` generation.
   */
  ANTHROPIC_MODEL: z.string().default('claude-sonnet-4-6'),
  /**
   * Auto-injected by Vercel in production builds; absent locally. Used as a
   * diagnostic suffix on the X-Client-Version header sent to the worker.
   */
  VERCEL_GIT_COMMIT_SHA: z.string().optional(),
});

const parsedEnv = envSchema.safeParse({
  NEXT_PUBLIC_SUPABASE_URL: process.env.NEXT_PUBLIC_SUPABASE_URL,
  NEXT_PUBLIC_SUPABASE_ANON_KEY: process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY,
  SUPABASE_SERVICE_ROLE_KEY: process.env.SUPABASE_SERVICE_ROLE_KEY,
  PYTHON_WORKER_API_KEY: process.env.PYTHON_WORKER_API_KEY,
  SHARED_SECRET_KEY: process.env.SHARED_SECRET_KEY,
  NODE_ENV: process.env.NODE_ENV,
  TOOL_WORKER_URL: process.env.TOOL_WORKER_URL,
  GEMINI_API_KEY: process.env.GEMINI_API_KEY,
  GEMINI_MODEL: process.env.GEMINI_MODEL,
  GEMINI_EMBEDDING_MODEL: process.env.GEMINI_EMBEDDING_MODEL,
  ANTHROPIC_API_KEY: process.env.ANTHROPIC_API_KEY,
  ANTHROPIC_MODEL: process.env.ANTHROPIC_MODEL,
  VERCEL_GIT_COMMIT_SHA: process.env.VERCEL_GIT_COMMIT_SHA,
});

if (!parsedEnv.success) {
  const errors = parsedEnv.error.flatten().fieldErrors;
  console.error('❌ Missing or Invalid Environment Variables:', JSON.stringify(errors, null, 2));

  // Crash loudly at boot rather than silently operating with missing config.
  // A clear startup error is far easier to diagnose than mysterious runtime failures,
  // and "URL is set" should never be a runtime feature flag for dev vs prod behavior.
  throw new Error(
    `CRITICAL: Application cannot start — invalid environment variables: ${JSON.stringify(errors)}`
  );
}

export const env = parsedEnv.data;
