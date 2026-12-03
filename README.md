# Tool Nest — showcase excerpt

## What it is

Tool Nest is a private, bilingual (English/Spanish) web portal of document-processing tools for the staff
of an accounting company. Users sign in, see only the tools their role allows, and upload files: bank
statement PDFs to be tagged transaction by transaction, Excel workbooks to consolidate or flatten, PDFs to
merge, SAT tax exports to convert into import reports, and so on. A Next.js 16 / React 19 app on Vercel
handles authentication, authorization and the UI, and sends the heavy work to a single FastAPI Python worker
on Railway that has OCR (Tesseract), PDF and spreadsheet libraries installed. For the company's directors
there is also an admin-only assistant that turns a plain-language request into a Python script and runs it
against their uploaded files inside a restricted sandbox.

## My role

I was the developer of the codebase: the Next.js app, the Python worker, the Supabase schema and policies,
CI, and deployment on Vercel and Railway.

## Tech stack

- **Web:** Next.js 16 (App Router), React 19, TypeScript (strict), Tailwind CSS 4, Zod, `jose` for JWTs
- **Auth and data:** Supabase (Postgres, Auth, row-level security)
- **Worker:** Python 3.11, FastAPI, pandas, openpyxl, pdfplumber, PyMuPDF, Tesseract OCR, PyJWT; Docker on Railway
- **AI features:** Gemini as a chat router, Anthropic Claude for script generation (both optional)
- **Quality:** Playwright e2e, pytest, Ruff, pip-audit and `npm audit` gates, ESLint with `eslint-plugin-security`

## Architecture

```mermaid
flowchart LR
  B["Browser"]
  subgraph Vercel["Vercel — Next.js 16"]
    MW["middleware.ts\nsession refresh + CSP"]
    TR["Tool routes\ncreateToolRoute()"]
    TK["/api/tools/direct-upload-token\nissues 5-min JWT"]
    AI["Admin assistant\n(chat router + script generation)"]
  end
  SB[("Supabase\nAuth + Postgres + RLS\nprofiles, tools, tool_usage")]
  subgraph Railway["Railway — FastAPI worker (Docker)"]
    AU["auth.py\nshared secret OR endpoint-bound JWT"]
    RT["/process, /process-generic,\n/process-multi, /extract"]
    SX["/run-script\nsandbox.py: scrubbed env, rlimits"]
  end
  B --> MW
  B -- "small requests" --> TR
  TR -- "authorizeTool()" --> SB
  TR -- "proxy + X-Internal-Secret" --> AU
  B -- "1. ask for token" --> TK
  TK -- "authorizeTool()" --> SB
  B -- "2. large upload direct,\nJWT in header" --> AU
  AI -- "generated script + files" --> AU
  AU --> RT
  AU --> SX
```

Two upload paths reach the same worker. Small requests go through a Next.js route that checks permissions
and proxies the form data with a server-side secret. Large uploads would exceed Vercel's 4.5 MB function
body limit, so the browser first asks Vercel for a short-lived token, then posts the files straight to the
worker. The token is an HS256 JWT bound to one tool and one worker endpoint and expires after five minutes.

## Notable problems solved

1. **One declarative factory for every tool route.** `lib/create-tool-route.ts` builds the POST handler
   (authorize, parse form data, check required files, run a per-tool `validate` hook, log usage, proxy)
   from a small config object, so each route is a few lines (`app/api/tools/bank-tagger/route.ts`,
   `app/api/tools/iva-import-generator/route.ts`) and the security checks cannot drift between tools.
2. **Getting past Vercel's payload limit without opening the worker.** `app/api/tools/direct-upload-token/route.ts`
   only signs tokens for an allowlist of tool/endpoint pairs after checking the user's permission, and
   `modules/backend-services/statement-tagger/auth.py` rejects a token whose `endpoint` claim does not match
   the request path. The browser side is in `app/dashboard/tools/excel-consolidator/page.tsx`; the
   contract is pinned by `tests/test_auth.py`.
3. **Fail-closed worker auth.** The worker refuses to start if no secret is configured, unless a developer
   sets an explicit `ALLOW_UNAUTHENTICATED=1`. An earlier version silently accepted every request on any host
   that was not Railway; the tests now lock in the new behavior.
4. **Running generated scripts with limits.** `routes/runtime.py` screens the script's AST for disallowed
   imports and calls, then `sandbox.py` runs it with an allowlisted environment (no secrets), CPU, memory,
   file-size and file-descriptor limits, its own process group, and a wall-clock timeout that kills
   grandchildren too (`tests/test_sandbox.py`). Scanned PDFs can be OCR'd first so the script can read them.
5. **Not trusting uploads.** `mime_guard.py` checks magic bytes against the declared extension and checks
   ZIPs for member count, total uncompressed size and path traversal before extracting. On the way back,
   `lib/safe-upstream.ts` only forwards short, path-free error messages to the browser and builds
   `Content-Disposition` headers that cannot be split by a crafted filename.
6. **Closing a privilege-escalation hole in RLS.** The original "users update own profile" policy had no
   `WITH CHECK`, so any signed-in user could call Supabase directly and promote themselves to Admin.
   `supabase/migrations/20260430000000_fix_profile_update_with_check.sql` freezes `role`, `email` and
   `allowed_tools` for non-admin writes using `SECURITY DEFINER` helpers.
7. **Role plus per-user permissions.** `lib/tool-auth.ts` grants access to admins, then to users with an
   explicit `allowed_tools` list (an empty list means no tools), then falls back to the tool's
   `allowed_roles`. Postgres enforces the role side again through RLS (`supabase/migrations/`), so a
   direct database call cannot see tools the role does not allow.
8. **Shared OCR and layout helpers for the statement parsers.** Each bank layout has its own parser (not
   included); the common OCR gate, page scaling and word-to-line grouping were pulled into
   `base_tagger.py` with tests that pin each layout's tolerance (`tests/test_base_tagger.py`).

Smaller pieces worth a look: `lib/env.ts` (Zod-validated config that crashes at boot instead of failing at
runtime), `middleware.ts` (Content-Security-Policy on every response), `app/api/auth/login/route.ts`
(rate limiting keyed on IP plus normalized email, audit logging), the hardened non-root `Dockerfile`, and
`.github/workflows/python-ci.yml` (Ruff, pip-audit, pytest with Tesseract installed).

## What's in this excerpt / what's left out

Included: the tool-route factory and proxy, the direct-upload token flow on both sides, the worker's auth,
sandbox, upload validation and main routes, selected Supabase migrations, one tool page, tests, the
Dockerfile and CI workflow.

Left out: the per-bank statement parsers and their registry, the other tool scripts, the AI assistant's
prompt and orchestration code, most UI pages and components, translations, seed scripts, internal
planning documents, branding, deployment identifiers and secrets. Customer-specific code and any real
financial data are not part of this excerpt. One form field was renamed to a neutral name
(`layout_mode`), so `routes/process.py` refers to a module that is not included.

## Resumen en español

Tool Nest es un portal web privado y bilingüe con herramientas para procesar documentos, hecho para el
personal de una empresa contable. Cada usuario ve solo las herramientas que su rol permite y sube archivos:
estados de cuenta en PDF para etiquetar movimiento por movimiento, libros de Excel para consolidar, PDFs para
unir o exportaciones del SAT para convertirlas en reportes. La app en Next.js 16 y React 19 corre en Vercel
y se encarga del inicio de sesión, los permisos y la interfaz; el trabajo pesado lo hace un worker de
FastAPI en Railway con OCR y librerías de PDF y Excel. Para archivos grandes, el navegador pide a Vercel un
token JWT de cinco minutos ligado a un solo endpoint y sube los archivos directo al worker, sin pasar por el
límite de Vercel. Los directivos también tienen un asistente que genera scripts de Python a partir de una
petición en lenguaje natural y los ejecuta en un entorno aislado con límites de CPU, memoria y tiempo. Fui
el desarrollador del código. Este extracto incluye la fábrica de rutas, el flujo de tokens, el sandbox, las
migraciones con RLS y varias pruebas; se omiten los parsers por banco, los datos financieros, la marca y
los identificadores de despliegue.

---

Curated excerpt of a private codebase, shared for portfolio review. © Daniel Zamudio. All rights reserved.
