'use client';

import React, { useState } from 'react';
import { FileUp, Download, Loader2, AlertCircle, CheckCircle2, FileSpreadsheet } from 'lucide-react';
import { Button } from '@/components/atoms/Button';
import { Alert } from '@/components/molecules/Alert';
import { useLanguage } from '@/lib/i18n';

/**
 * ExcelConsolidatorPage component provides a tool for merging multiple Excel files into a single consolidated workbook.
 *
 * ARCHITECTURE: Files are uploaded DIRECTLY to the Railway Python worker to avoid
 * Vercel's 4.5 MB function payload limit. Auth is still enforced through Vercel
 * via a lightweight token endpoint.
 *
 * Flow:
 *   1. GET /api/tools/excel-consolidator/token  → auth check → { workerUrl, token }
 *   2. POST <workerUrl> directly with files      → Railway processes, returns .xlsx blob
 *
 * @returns {JSX.Element} The rendered Excel consolidator page.
 */
const ExcelConsolidatorPage = () => {
  const { t } = useLanguage();
  const [inputFiles, setInputFiles] = useState<FileList | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [colThreshold, setColThreshold] = useState<number>(4);
  const [rowThreshold, setRowThreshold] = useState<number>(6);

  // 50MB per individual file — Railway has no aggregate limit
  const MAX_FILE_SIZE = 50 * 1024 * 1024;

  /**
   * Handles the file input change event for multiple Excel files.
   * Validates each file's size and updates the component state.
   */
  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      const files = Array.from(e.target.files);
      const oversizedFile = files.find(file => file.size > MAX_FILE_SIZE);

      if (oversizedFile) {
        setError(t('fileTooLarge'));
        setInputFiles(null);
        return;
      }

      setInputFiles(e.target.files);
      setError(null);
      setSuccess(null);
    }
  };

  /**
   * Handles the form submission to consolidate selected Excel files.
   * Step 1: Authenticate through Vercel (tiny request — just auth, no files).
   * Step 2: Upload files DIRECTLY to Railway (bypasses Vercel's 4.5 MB limit).
   */
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputFiles || inputFiles.length === 0) {
      setError(t('pleaseSelectExcel'));
      return;
    }

    const files = Array.from(inputFiles);
    if (files.some(file => file.size > MAX_FILE_SIZE)) {
      setError(t('fileTooLarge'));
      return;
    }

    setLoading(true);
    setError(null);
    setSuccess(null);

    try {
      // Step 1: Auth check — tiny GET request to Vercel (no file payload)
      const tokenRes = await fetch('/api/tools/direct-upload-token?toolId=t_excel_consolidator&endpoint=/process-multi');
      if (!tokenRes.ok) {
        const data = await tokenRes.json().catch(() => ({}));
        throw new Error(data.error || 'Authentication failed. Please try again.');
      }
      const { workerUrl, token } = await tokenRes.json();

      // Step 2: Upload files DIRECTLY to Railway (no Vercel limit)
      const formData = new FormData();
      for (let i = 0; i < inputFiles.length; i++) {
        formData.append('files', inputFiles[i]);
      }
      formData.append('tool', 'excel-consolidator');
      formData.append('col_threshold', String(colThreshold));
      formData.append('row_threshold', String(rowThreshold));

      const response = await fetch(workerUrl, {
        method: 'POST',
        body: formData,
        headers: {
          'X-Internal-Secret': token,
        },
      });

      if (!response.ok) {
        // Railway/FastAPI returns { detail: "..." } on errors
        let errorMessage = t('failedToProcess');
        const contentType = response.headers.get('content-type') || '';
        if (contentType.includes('application/json')) {
          try {
            const data = await response.json();
            errorMessage = data.detail || data.error || errorMessage;
          } catch {
            // ignore JSON parse failures
          }
        }
        throw new Error(errorMessage);
      }

      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'Consolidated_Report_' + new Date().toISOString().split('T')[0] + '.xlsx';
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);

      setSuccess(t('excelConsolidateSuccess'));
    } catch (err: any) {
      setError(err.message || t('errorProcessing'));
    } finally {
      setLoading(false);
    }
  };

  const totalSizeMB = inputFiles
    ? (Array.from(inputFiles).reduce((sum, f) => sum + f.size, 0) / 1024 / 1024).toFixed(1)
    : '0';

  return (
    <div className="container mx-auto px-4 py-8 max-w-4xl">
      <div className="bg-surface-raised rounded-2xl border border-border overflow-hidden shadow-xl">
        <div className="p-8 border-b border-border">
          <div className="flex items-center gap-4 mb-2">
            <div className="w-12 h-12 bg-accent-600/20 rounded-xl flex items-center justify-center">
              <FileSpreadsheet className="w-6 h-6 text-accent-400" />
            </div>
            <div>
              <h1 className="text-2xl font-bold text-heading">{t('excelConsolidatorName')}</h1>
              <p className="text-muted text-sm">{t('excelConsolidatorShortDesc')}</p>
            </div>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="p-8 space-y-8">
          <div className="space-y-3">
            <label className="text-sm font-medium text-body">{t('selectMultipleExcel')}</label>
            <div className={`relative border-2 border-dashed rounded-xl p-8 transition-colors ${inputFiles ? 'border-accent-500 bg-accent-500/5' : 'border-border hover:border-border-strong bg-surface'}`}>
              <input
                type="file"
                multiple
                accept=".xlsx, .xls"
                onChange={handleFileChange}
                className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
              />
              <div className="flex flex-col items-center justify-center text-center">
                <div className="w-12 h-12 bg-surface-elevated rounded-full flex items-center justify-center mb-4">
                  <FileUp className={`w-6 h-6 ${inputFiles ? 'text-accent-400' : 'text-subtle'}`} />
                </div>
                {inputFiles ? (
                  <div>
                    <p className="text-heading font-medium">{inputFiles.length} {t('filesSelected')}</p>
                    <p className="text-subtle text-xs mt-1">
                      {totalSizeMB} MB total &mdash; {t('readyToMerge')}
                    </p>
                  </div>
                ) : (
                  <div>
                    <p className="text-body font-medium">{t('clickOrDragToUpload')}</p>
                    <p className="text-subtle text-xs mt-1">{t('supportsExcel')}</p>
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="space-y-3">
            <label className="text-sm font-medium text-body">{t('cleanupSettings')}</label>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-1">
                <label htmlFor="col-threshold" className="text-xs text-subtle">
                  {t('columnThresholdLabel')}
                </label>
                <input
                  id="col-threshold"
                  type="number"
                  min={0}
                  max={1000}
                  value={colThreshold}
                  onChange={(e) => setColThreshold(Math.min(1000, Math.max(0, Number(e.target.value) || 0)))}
                  className="w-full px-3 py-2 rounded-lg bg-surface border border-border text-body focus:outline-none focus:border-accent-500"
                />
                <p className="text-xs text-subtle">{t('columnThresholdHelp')}</p>
              </div>
              <div className="space-y-1">
                <label htmlFor="row-threshold" className="text-xs text-subtle">
                  {t('rowThresholdLabel')}
                </label>
                <input
                  id="row-threshold"
                  type="number"
                  min={0}
                  max={1000}
                  value={rowThreshold}
                  onChange={(e) => setRowThreshold(Math.min(1000, Math.max(0, Number(e.target.value) || 0)))}
                  className="w-full px-3 py-2 rounded-lg bg-surface border border-border text-body focus:outline-none focus:border-accent-500"
                />
                <p className="text-xs text-subtle">{t('rowThresholdHelp')}</p>
              </div>
            </div>
          </div>

          {error && (
            <Alert type="error">
              <div className="flex items-center gap-2">
                <AlertCircle className="w-4 h-4" />
                <span>{error}</span>
              </div>
            </Alert>
          )}

          {success && (
            <Alert type="success">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4" />
                <span>{success}</span>
              </div>
            </Alert>
          )}

          <Button
            type="submit"
            disabled={loading || !inputFiles}
            className="w-full py-6 text-lg font-semibold bg-accent-600 hover:bg-accent-700 text-heading"
          >
            {loading ? (
              <div className="flex items-center gap-2">
                <Loader2 className="w-5 h-5 animate-spin" />
                <span>{t('consolidatingWorkbooks')}</span>
              </div>
            ) : (
              <div className="flex items-center gap-2">
                <Download className="w-5 h-5" />
                <span>{t('consolidateAndDownload')}</span>
              </div>
            )}
          </Button>
        </form>

        <div className="px-8 py-6 bg-surface/50 border-t border-border">
          <h3 className="text-sm font-semibold text-body mb-3">{t('howItWorks')}</h3>
          <ul className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-2">
            <li className="flex items-center gap-2 text-xs text-subtle">
              <div className="w-1.5 h-1.5 rounded-full bg-accent-500"></div>
              {t('mergeSheetsMatching')}
            </li>
            <li className="flex items-center gap-2 text-xs text-subtle">
              <div className="w-1.5 h-1.5 rounded-full bg-accent-500"></div>
              {t('maintainFormatting')}
            </li>
            <li className="flex items-center gap-2 text-xs text-subtle">
              <div className="w-1.5 h-1.5 rounded-full bg-accent-500"></div>
              {t('autoSummary')}
            </li>
            <li className="flex items-center gap-2 text-xs text-subtle">
              <div className="w-1.5 h-1.5 rounded-full bg-accent-500"></div>
              {t('handleColumnStructures')}
            </li>
          </ul>
        </div>
      </div>
    </div>
  );
};

export default ExcelConsolidatorPage;
