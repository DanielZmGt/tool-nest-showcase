import { createToolRoute } from '@/lib/create-tool-route';

/**
 * IVA IMPORT GENERATOR API ROUTE
 *
 * Accepts a .zip file containing SAT .asc export files (suffixes 557, 551, 505, 701).
 * The worker extracts the ZIP, converts .asc → .xlsx, and merges them into the
 * final IVA_Importaciones.xlsx report.
 */
export const POST = createToolRoute({
  toolId: 't_iva_import_generator',
  remoteEndpoint: '/process-generic',
  requiredFiles: [{ name: 'file' }],
  toolDispatchName: 'iva-import-generator',
  contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  ext: 'xlsx',
  fileName: 'IVA_Importaciones.xlsx',
  missingFilesError: 'No file uploaded.',
  errorLabel: 'IVA Import Generator',
  errorMessageFallback: 'An error occurred during IVA import generation.',

  validate: (formData) => {
    const file = formData.get('file') as File | null;
    if (file && !file.name.toLowerCase().endsWith('.zip')) {
      return 'Please upload a .zip file containing your .asc SAT export files.';
    }
    return null;
  },
});
