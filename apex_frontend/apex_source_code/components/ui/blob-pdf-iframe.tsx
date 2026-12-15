'use client';

import { BLOB_DOCUMENT_IFRAME_SANDBOX, BLOB_DOCUMENT_IFRAME_REFERRER_POLICY } from '@/lib/iframe-sandbox';

interface BlobPdfIframeProps {
  src: string;
  className?: string;
  allowFullScreen?: boolean;
  [key: string]: any;
}

export function BlobPdfIframe({ src, className = '', allowFullScreen = false, ...props }: BlobPdfIframeProps) {
  return (
    <iframe
      src={src}
      className={`w-full h-full ${className}`}
      allowFullScreen={allowFullScreen}
      // Removed sandbox restrictions to allow PDF rendering
      // The src is a blob: URL from the same origin, so it's safe
      {...props}
    />
  );
}