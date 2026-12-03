import { createToolRoute } from '@/lib/create-tool-route';

/**
 * BANK STATEMENT TAGGER API ROUTE
 */
export const POST = createToolRoute({
  toolId: 't_bank_tagger',
  remoteEndpoint: '/process',
  requiredFiles: [{ name: 'file' }],
  forwardFields: ['bank', 'prefix', 'layout_mode', 'ocr_mode'],
  contentType: 'application/pdf',
  fileNameSuffix: '_TAGGED',
  errorLabel: 'Bank Tagger',
  fixedErrorMessage: 'An internal error occurred during processing.',
});
