import React, { useRef, useState } from 'react';
import { Upload, FileText, FileSpreadsheet, File as FileIcon, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { CHAT_ALLOWED_EXTENSIONS } from '@/lib/config/allowed-uploads';
import { cn } from '@/lib/utils';

interface SourceDropzoneProps {
  files: File[];
  onFilesChange: (files: File[]) => void;
  maxFiles?: number;
  maxFileSize?: number; // in bytes
}

const DEFAULT_ALLOWED: string[] = [
  ...CHAT_ALLOWED_EXTENSIONS,
  '.pdf', '.docx', '.doc', '.xlsx', '.xls', '.xlsm', '.csv', '.txt', '.pptx',
];

export const SourceDropzone: React.FC<SourceDropzoneProps> = ({
  files,
  onFilesChange,
  maxFiles = 5,
  maxFileSize = 500 * 1024 * 1024, // 500 MB
}) => {
  const [isDragging, setIsDragging] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const formatFileSize = (bytes: number): string => {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`;
  };

  const getFileIcon = (fileName: string) => {
    const ext = fileName.toLowerCase().slice(fileName.lastIndexOf('.'));
    if (['.xlsx', '.xls', '.xlsm', '.csv'].includes(ext)) {
      return <FileSpreadsheet className="w-4 h-4 text-emerald-600 shrink-0" />;
    }
    if (['.pdf', '.docx', '.doc', '.txt'].includes(ext)) {
      return <FileText className="w-4 h-4 text-blue-600 shrink-0" />;
    }
    return <FileIcon className="w-4 h-4 text-muted-foreground shrink-0" />;
  };

  const validateAndAddFiles = (newFiles: FileList | File[]) => {
    setErrorMsg(null);
    const validToAdd: File[] = [];
    const currentNames = new Set(files.map((f) => f.name.toLowerCase()));

    for (let i = 0; i < newFiles.length; i++) {
      const file = newFiles[i];
      const ext = '.' + file.name.split('.').pop()?.toLowerCase();

      if (!DEFAULT_ALLOWED.includes(ext)) {
        setErrorMsg(`"${file.name}" has an unsupported file format.`);
        continue;
      }

      if (file.size > maxFileSize) {
        setErrorMsg(`"${file.name}" exceeds the maximum 500 MB file limit.`);
        continue;
      }

      if (!currentNames.has(file.name.toLowerCase())) {
        validToAdd.push(file);
        currentNames.add(file.name.toLowerCase());
      }
    }

    if (files.length + validToAdd.length > maxFiles) {
      setErrorMsg(`You can attach up to ${maxFiles} files maximum.`);
      const remainingSlots = Math.max(0, maxFiles - files.length);
      onFilesChange([...files, ...validToAdd.slice(0, remainingSlots)]);
    } else {
      onFilesChange([...files, ...validToAdd]);
    }
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);

    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      validateAndAddFiles(e.dataTransfer.files);
    }
  };

  const removeFile = (index: number) => {
    const updated = files.filter((_, i) => i !== index);
    onFilesChange(updated);
  };

  return (
    <div className="space-y-3">
      {/* Drop area */}
      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onClick={() => fileInputRef.current?.click()}
        className={cn(
          'border-2 border-dashed rounded-xl p-5 text-center cursor-pointer transition-all duration-200 select-none flex flex-col items-center justify-center gap-2',
          isDragging
            ? 'border-[#4F46E5] bg-[#4F46E5]/10 scale-[0.99]'
            : 'border-zinc-700 hover:border-zinc-500 hover:bg-zinc-900/60 bg-zinc-900/30'
        )}
      >
        <div className="w-10 h-10 rounded-full bg-zinc-800 flex items-center justify-center text-zinc-300">
          <Upload className="w-5 h-5" />
        </div>
        <div>
          <span className="text-xs font-semibold text-white">
            Click to upload
          </span>{' '}
          <span className="text-xs text-zinc-400">or drag and drop</span>
        </div>
        <p className="text-[11px] text-zinc-400">
          PDF, Word, Excel, CSV, or Text (up to {maxFiles} files, 500 MB each)
        </p>

        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept=".pdf,.docx,.doc,.xlsx,.xls,.xlsm,.csv,.txt,.pptx,.eml,.msg,.html"
          className="hidden"
          onChange={(e) => {
            if (e.target.files && e.target.files.length > 0) {
              validateAndAddFiles(e.target.files);
              e.target.value = '';
            }
          }}
        />
      </div>

      {errorMsg && (
        <p className="text-xs text-destructive font-medium px-1">{errorMsg}</p>
      )}

      {/* Selected file list */}
      {files.length > 0 && (
        <div className="space-y-2">
          <div className="text-[11px] font-medium text-muted-foreground px-1">
            Attached source files ({files.length}/{maxFiles})
          </div>
          <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1">
            {files.map((file, idx) => (
              <div
                key={`${file.name}-${idx}`}
                className="bg-zinc-900 border border-zinc-800 rounded-lg p-2 flex items-center justify-between gap-2 transition-colors hover:bg-zinc-800"
              >
                <div className="flex items-center gap-2 min-w-0">
                  {getFileIcon(file.name)}
                  <div className="min-w-0">
                    <p
                      className="text-xs font-medium text-white truncate"
                      title={file.name}
                    >
                      {file.name}
                    </p>
                    <p className="text-[10px] text-zinc-400">
                      {formatFileSize(file.size)}
                    </p>
                  </div>
                </div>

                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  aria-label={`Remove ${file.name}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    removeFile(idx);
                  }}
                  className="h-6 w-6 p-0 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                >
                  <X className="w-3.5 h-3.5" />
                </Button>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
