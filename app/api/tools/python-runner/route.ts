import { NextRequest, NextResponse } from 'next/server';
import { requireAdmin } from '@/lib/require-admin';
import { proxyToWorker } from '@/lib/tool-proxy';

/**
 * POST /api/tools/python-runner
 *
 * Receives a Python script + input files, proxies to the FastAPI
 * /run-script endpoint on the Python worker service.
 *
 * FormData fields:
 *   - script: string (Python source code)
 *   - output_filename: string (expected output filename)
 *   - files: File[] (input files)
 */
export async function POST(request: NextRequest) {
  // 1. Auth — Admin only
  const { errorResponse } = await requireAdmin();
  if (errorResponse) return errorResponse;

  try {
    // 2. Parse incoming FormData
    const formData = await request.formData();
    const script = formData.get('script') as string;
    const outputFilename = (formData.get('output_filename') as string) || 'output.xlsx';

    if (!script || typeof script !== 'string') {
      return NextResponse.json({ error: 'Script is required.' }, { status: 400 });
    }

    const ocrPreprocess = (formData.get('ocr_preprocess') as string) || 'false';

    // 3. Build FormData for the Python worker
    const workerFormData = new FormData();
    workerFormData.append('script', script);
    workerFormData.append('output_filename', outputFilename);
    workerFormData.append('ocr_preprocess', ocrPreprocess);

    // Forward uploaded input files
    const files = formData.getAll('files');
    for (const file of files) {
      if (file instanceof File) {
        workerFormData.append('files', file);
      }
    }

    // 4. Proxy to Python worker's /run-script endpoint
    return await proxyToWorker({
      endpoint: '/run-script',
      toolId: 'custom_script',
      formData: workerFormData,
      fileName: outputFilename,
    });
  } catch (error) {
    console.error('Python runner error:', error);
    return NextResponse.json(
      { error: 'An internal error occurred during script execution.' },
      { status: 500 },
    );
  }
}
