import { NextResponse } from 'next/server';
import { env } from '@/lib/env';
import { buildContentDisposition, safeUpstreamError } from '@/lib/safe-upstream';
import pkg from '@/package.json';

// Diagnostic identifier sent on every worker call. Vercel injects
// VERCEL_GIT_COMMIT_SHA in production; locally it falls back to "local".
const COMMIT_SHA = env.VERCEL_GIT_COMMIT_SHA?.slice(0, 7) ?? 'local';
const CLIENT_VERSION = `${pkg.version}+${COMMIT_SHA}`;

interface ProxyOptions {
  endpoint: string;
  toolId: string;
  formData: FormData;
  contentType?: string;
  fileNameSuffix?: string;
  ext?: string;
  fileName?: string; // Explicit filename override
}

/**
 * Proxies a request to the Python microservice worker.
 * Handles API key injection, error handling, and response transformation.
 *
 * @param {ProxyOptions} options - The options for proxying the request, including endpoint, tool ID, and form data.
 * @returns {Promise<NextResponse>} A Promise that resolves to a NextResponse containing the worker's response or an error.
 */
export async function proxyToWorker(options: ProxyOptions) {
  const { endpoint, toolId, formData, contentType, fileNameSuffix = '_PROCESSED', ext, fileName } = options;
  
  try {
    const baseUrl = env.TOOL_WORKER_URL;

    // Determine target URL: endpoint could be '/process', '/extract', etc.
    // If endpoint is already a full URL, use it as-is. Otherwise append to the base (strip any trailing slash first).
    const workerUrl = endpoint.startsWith('http')
        ? endpoint
        : `${baseUrl.replace(/\/$/, '')}${endpoint}`;

    const response = await fetch(workerUrl, {
      method: 'POST',
      body: formData,
      headers: {
        'X-Internal-Secret': env.SHARED_SECRET_KEY || env.PYTHON_WORKER_API_KEY,
        'X-Client-Version': CLIENT_VERSION,
      },
    });

    if (!response.ok) {
      const errorText = await response.text();
      console.error(`Worker error (${toolId}):`, errorText);

      const errorMessage = safeUpstreamError(
        errorText,
        'Processing failed. Please check your file and try again.',
      );

      return NextResponse.json(
        { error: errorMessage },
        { status: response.status }
      );
    }

    const blob = await response.blob();
    const headers: Record<string, string> = {
      'Content-Type': contentType || response.headers.get('Content-Type') || 'application/octet-stream',
    };

    // Filename determination
    if (fileName) {
      headers['Content-Disposition'] = buildContentDisposition(fileName);
    } else {
      // Attempt to determine filename from original file in formData
      const originalFile = formData.get('file') || formData.get('input_file') || formData.get('excel_file') || formData.get('files');
      if (originalFile instanceof File) {
        const originalName = originalFile.name;
        const extension = ext || originalName.split('.').pop() || '';
        const baseName = originalName.substring(0, originalName.lastIndexOf('.'));
        const newName = `${baseName}${fileNameSuffix}.${extension}`;
        headers['Content-Disposition'] = buildContentDisposition(newName);
      }
    }

    // Forward custom headers from the worker (e.g. script execution summary)
    const scriptSummary = response.headers.get('X-Script-Summary');
    if (scriptSummary) {
      headers['X-Script-Summary'] = scriptSummary;
    }

    return new NextResponse(blob, { headers });

  } catch (error: any) {
    console.error(`Proxy failure (${toolId}):`, error);
    return NextResponse.json(
      { error: 'An internal error occurred during processing.' },
      { status: 500 }
    );
  }
}
