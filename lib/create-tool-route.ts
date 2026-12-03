import { NextRequest, NextResponse } from 'next/server';
import { authorizeTool } from '@/lib/tool-auth';
import { proxyToWorker } from '@/lib/tool-proxy';
import { logToolUsage } from '@/lib/tool-usage';

/**
 * Declarative configuration for a single tool's file inputs.
 */
export interface FileRequirement {
  /** Form field name the client sends. */
  name: string;
  /** True if the field carries multiple files (uses getAll). Defaults to false. */
  multiple?: boolean;
  /** Whether the request is rejected if this file is missing. Defaults to true. */
  required?: boolean;
}

/**
 * Configuration for a tool route. A factory function builds the POST handler
 * from this — auth, form parsing, validation, and remote proxying all happen
 * uniformly; the per-tool variations are confined to this config object.
 *
 * All tool processing runs in the same Python worker microservice (remote in
 * prod, docker-compose in dev). There is no second code path.
 */
export interface ToolRouteConfig {
  /** Unique tool id used for authorization and logging (e.g., 't_bank_tagger'). */
  toolId: string;
  /** Remote worker endpoint path (e.g., '/process' or '/process-generic'). */
  remoteEndpoint: string;
  /** File fields expected on the incoming request. */
  requiredFiles: FileRequirement[];
  /**
   * Extra string form fields to forward verbatim to the remote worker when
   * building the outbound FormData. Values that aren't present are skipped.
   */
  forwardFields?: string[];
  /**
   * Some shared worker endpoints dispatch on a `tool=<name>` field. When set,
   * this value is appended to the outbound FormData.
   */
  toolDispatchName?: string;
  /**
   * If true, the original request formData is forwarded to the worker as-is
   * instead of building a fresh one from requiredFiles/forwardFields. Useful
   * when every field on the request should pass through unchanged.
   */
  passthroughFormData?: boolean;
  /** Content-Type of the response returned to the browser. */
  contentType?: string;
  /** Suffix used to derive the download filename from the input file name. */
  fileNameSuffix?: string;
  /** Explicit download filename override (wins over fileNameSuffix). */
  fileName?: string;
  /** File extension used when deriving a filename. */
  ext?: string;
  /**
   * Optional pre-remote validation. Return an error message to reject the
   * request with 400, or null to accept it. Runs after file presence checks.
   */
  validate?: (formData: FormData) => string | null;
  /** Message used when no required files are found. */
  missingFilesError?: string;
  /**
   * When set, all 500 responses use this fixed message (the thrown error's
   * message is never exposed to the client). When omitted, the handler uses
   * `error.message || errorMessageFallback`.
   */
  fixedErrorMessage?: string;
  /** Fallback for 500 responses when the thrown error has no message. */
  errorMessageFallback?: string;
  /** Human-readable label for server-side error logs. Defaults to toolId. */
  errorLabel?: string;
}

/**
 * Builds a Next.js route POST handler from a declarative tool config.
 *
 * The handler:
 *   1. Authorizes the caller via `authorizeTool`.
 *   2. Parses FormData and verifies required files are present.
 *   3. Runs any tool-specific validation.
 *   4. Proxies the request to the Python worker via `proxyToWorker`.
 */
export function createToolRoute(config: ToolRouteConfig) {
  return async function POST(request: NextRequest): Promise<NextResponse> {
    const { toolId } = config;

    try {
      // 1. AUTHORIZATION
      const { authorized, error: authError } = await authorizeTool(toolId);
      if (!authorized) {
        return NextResponse.json(
          { error: authError || 'Forbidden: Access denied.' },
          { status: authError?.includes('Unauthorized') ? 401 : 403 }
        );
      }

      // 2. PARSE FORM DATA
      const formData = await request.formData();

      // 3. REQUIRED FILE CHECKS
      for (const req of config.requiredFiles) {
        const isRequired = req.required !== false;
        if (!isRequired) continue;

        if (req.multiple) {
          const files = formData.getAll(req.name) as File[];
          if (!files || files.length === 0) {
            return NextResponse.json(
              { error: config.missingFilesError || 'No files uploaded' },
              { status: 400 }
            );
          }
        } else {
          const file = formData.get(req.name) as File | null;
          if (!file) {
            return NextResponse.json(
              { error: config.missingFilesError || 'No file uploaded' },
              { status: 400 }
            );
          }
        }
      }

      // 4. CUSTOM VALIDATION
      if (config.validate) {
        const validationError = config.validate(formData);
        if (validationError) {
          return NextResponse.json({ error: validationError }, { status: 400 });
        }
      }

      // 5. BUILD OUTBOUND FORM DATA
      let remoteFormData: FormData;

      if (config.passthroughFormData) {
        remoteFormData = formData;
      } else {
        remoteFormData = new FormData();

        // Append declared files
        for (const req of config.requiredFiles) {
          if (req.multiple) {
            const files = formData.getAll(req.name) as File[];
            files.forEach((file) => remoteFormData.append(req.name, file));
          } else {
            const file = formData.get(req.name) as File | null;
            if (file) remoteFormData.append(req.name, file);
          }
        }

        // Append forwarded string fields
        if (config.forwardFields) {
          for (const fieldName of config.forwardFields) {
            const value = formData.get(fieldName);
            if (value !== null) {
              remoteFormData.append(fieldName, value as string);
            }
          }
        }

        // Append tool dispatch name (for shared worker endpoints)
        if (config.toolDispatchName) {
          remoteFormData.append('tool', config.toolDispatchName);
        }
      }

      // 6. LOG USAGE (fire-and-forget, don't block the response)
      logToolUsage(toolId).catch(() => {});

      // 7. PROXY TO WORKER
      return await proxyToWorker({
        endpoint: config.remoteEndpoint,
        toolId,
        formData: remoteFormData,
        contentType: config.contentType,
        fileNameSuffix: config.fileNameSuffix,
        fileName: config.fileName,
        ext: config.ext,
      });
    } catch (error) {
      const label = config.errorLabel || toolId;
      console.error(`${label} API Error:`, error);

      const message = config.fixedErrorMessage || config.errorMessageFallback || 'An internal error occurred during processing.';

      return NextResponse.json({ error: message }, { status: 500 });
    }
  };
}
