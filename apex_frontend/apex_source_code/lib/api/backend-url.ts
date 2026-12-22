/**
 * Apex Python FastAPI base URL (health, chat proxy, conversations, upload, etc.).
 *
 * Prefer `NEXT_PUBLIC_BACKEND_URL` (marketplace + explicit override), then
 * `NEXT_PUBLIC_API_BASE_URL`, then `GET_TOKEN_URL` so `.env.local` can point at
 * localhost while a machine-wide `GET_TOKEN_URL` still targets a corporate/VPN host.
 */
import { getApiConfig } from "@/lib/config";

export function resolveApexBackendBaseUrl(): string {
  const config = getApiConfig();
  const raw =
    (process.env.NEXT_PUBLIC_BACKEND_URL || "").trim() ||
    process.env.NEXT_PUBLIC_API_BASE_URL ||
    process.env.GET_TOKEN_URL ||
    config.baseUrl;
  return raw.replace(/\/$/, "");
}

/**
 * NSE Helpdesk QA base URL for helpdesk-specific API calls.
 * Falls back to main backend URL if not configured.
 */
export function resolveHelpdeskBaseUrl(): string {
  const raw =
    (process.env.APEX_HELPDESK_QA_BASE || "").trim() ||
    resolveApexBackendBaseUrl();
  return raw.replace(/\/$/, "");
}

/**
 * PDF Service base URL for PDF generation and processing.
 * Falls back to main backend URL if not configured.
 */
export function resolvePdfServiceBaseUrl(): string {
  const raw =
    (process.env.APEX_PDF_SERVICE_BASE || "").trim() ||
    resolveApexBackendBaseUrl();
  return raw.replace(/\/$/, "");
}

/**
 * Resolve the complete PDF generation endpoint URL
 * Supports custom PDF service URL or falls back to main backend
 */
export function resolvePdfGenerationUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/generate-pdf`;
}

/**
 * Resolve the complete PDF conversion endpoint URL
 * Supports custom PDF service URL or falls back to main backend
 */
export function resolvePdfConversionUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/convert-html-to-pdf`;
}

/**
 * Resolve the complete PDF structured document endpoint URL
 * Supports custom PDF service URL or falls back to main backend
 */
export function resolvePdfStructuredUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/generate-structured-pdf`;
}

/**
 * Resolve the complete PDF health check endpoint URL
 * Used to check if PDF service is available
 */
export function resolvePdfHealthUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/health`;
}

/**
 * Resolve the complete PDF artifact download endpoint URL
 * Used to download generated PDF artifacts
 */
export function resolvePdfArtifactUrl(artifactId: string): string {
  const baseUrl = resolveApexBackendBaseUrl();
  return `${baseUrl}/api/artifacts/${encodeURIComponent(artifactId)}`;
}

/**
 * Resolve the complete PDF preview endpoint URL
 * Used to preview PDFs before download
 */
export function resolvePdfPreviewUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/preview-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF watermark endpoint URL
 * Used to apply watermarks to PDFs
 */
export function resolvePdfWatermarkUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/watermark-pdf`;
}

/**
 * Resolve the complete PDF signing endpoint URL
 * Used to digitally sign PDFs
 */
export function resolvePdfSigningUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/sign-pdf`;
}

/**
 * Resolve the complete PDF merge endpoint URL
 * Used to merge multiple PDFs into one
 */
export function resolvePdfMergeUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/merge-pdfs`;
}

/**
 * Resolve the complete PDF split endpoint URL
 * Used to split a PDF into multiple files
 */
export function resolvePdfSplitUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/split-pdf`;
}

/**
 * Resolve the complete PDF OCR endpoint URL
 * Used to extract text from scanned PDFs
 */
export function resolvePdfOcrUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/ocr-pdf`;
}

/**
 * Resolve the complete PDF optimization endpoint URL
 * Used to optimize PDF file size
 */
export function resolvePdfOptimizationUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/optimize-pdf`;
}

/**
 * Resolve the complete PDF metadata endpoint URL
 * Used to read or modify PDF metadata
 */
export function resolvePdfMetadataUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/metadata-pdf`;
}

/**
 * Resolve the complete PDF access control endpoint URL
 * Used to manage PDF access permissions
 */
export function resolvePdfAccessControlUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/access-control-pdf`;
}

/**
 * Resolve the complete PDF audit log endpoint URL
 * Used to retrieve PDF generation audit logs
 */
export function resolvePdfAuditLogUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/audit-log-pdf`;
}

/**
 * Resolve the complete PDF rate limit endpoint URL
 * Used to check PDF generation rate limits
 */
export function resolvePdfRateLimitUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/rate-limit-pdf`;
}

/**
 * Resolve the complete PDF cache endpoint URL
 * Used to manage PDF caching
 */
export function resolvePdfCacheUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/cache-pdf`;
}

/**
 * Resolve the complete PDF export endpoint URL
 * Used to export content to PDF format
 */
export function resolvePdfExportUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/export-pdf`;
}

/**
 * Resolve the complete PDF import endpoint URL
 * Used to import PDF content
 */
export function resolvePdfImportUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/import-pdf`;
}

/**
 * Resolve the complete PDF conversion status endpoint URL
 * Used to check PDF conversion status
 */
export function resolvePdfConversionStatusUrl(conversionId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/status-pdf/${encodeURIComponent(conversionId)}`;
}

/**
 * Resolve the complete PDF download endpoint URL
 * Used to download generated PDFs
 */
export function resolvePdfDownloadUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/download-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF delete endpoint URL
 * Used to delete generated PDFs
 */
export function resolvePdfDeleteUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/delete-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF list endpoint URL
 * Used to list user's generated PDFs
 */
export function resolvePdfListUrl(): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/list-pdfs`;
}

/**
 * Resolve the complete PDF share endpoint URL
 * Used to share PDFs with others
 */
export function resolvePdfShareUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/share-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF unshare endpoint URL
 * Used to revoke PDF sharing
 */
export function resolvePdfUnshareUrl(pdfId: string, shareId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/unshare-pdf/${encodeURIComponent(pdfId)}/${encodeURIComponent(shareId)}`;
}

/**
 * Resolve the complete PDF comment endpoint URL
 * Used to add comments to PDFs
 */
export function resolvePdfCommentUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/comment-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF annotation endpoint URL
 * Used to add annotations to PDFs
 */
export function resolvePdfAnnotationUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/annotate-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF form endpoint URL
 * Used to fill PDF forms
 */
export function resolvePdfFormUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/form-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF table of contents endpoint URL
 * Used to generate or modify PDF table of contents
 */
export function resolvePdfTocUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/toc-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF bookmark endpoint URL
 * Used to manage PDF bookmarks
 */
export function resolvePdfBookmarkUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/bookmark-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF search endpoint URL
 * Used to search PDF content
 */
export function resolvePdfSearchUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/search-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract text endpoint URL
 * Used to extract text from PDFs
 */
export function resolvePdfExtractTextUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-text-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract images endpoint URL
 * Used to extract images from PDFs
 */
export function resolvePdfExtractImagesUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-images-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract tables endpoint URL
 * Used to extract tables from PDFs
 */
export function resolvePdfExtractTablesUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-tables-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract metadata endpoint URL
 * Used to extract metadata from PDFs
 */
export function resolvePdfExtractMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract attachments endpoint URL
 * Used to extract attachments from PDFs
 */
export function resolvePdfExtractAttachmentsUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-attachments-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract layers endpoint URL
 * Used to extract layers from PDFs
 */
export function resolvePdfExtractLayersUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-layers-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract annotations endpoint URL
 * Used to extract annotations from PDFs
 */
export function resolvePdfExtractAnnotationsUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-annotations-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract forms endpoint URL
 * Used to extract forms from PDFs
 */
export function resolvePdfExtractFormsUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-forms-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract bookmarks endpoint URL
 * Used to extract bookmarks from PDFs
 */
export function resolvePdfExtractBookmarksUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-bookmarks-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract table of contents endpoint URL
 * Used to extract table of contents from PDFs
 */
export function resolvePdfExtractTocUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-toc-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract hyperlinks endpoint URL
 * Used to extract hyperlinks from PDFs
 */
export function resolvePdfExtractHyperlinksUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-hyperlinks-pdf/${encodeURIComponent(pdfId)}`;
}


/**
 * Resolve the complete PDF extract embedded files endpoint URL
 * Used to extract embedded files from PDFs
 */
export function resolvePdfExtractEmbeddedFilesUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-embedded-files-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract signatures endpoint URL
 * Used to extract digital signatures from PDFs
 */
export function resolvePdfExtractSignaturesUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-signatures-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract encryption endpoint URL
 * Used to extract encryption information from PDFs
 */
export function resolvePdfExtractEncryptionUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-encryption-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract security endpoint URL
 * Used to extract security information from PDFs
 */
export function resolvePdfExtractSecurityUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-security-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract properties endpoint URL
 * Used to extract document properties from PDFs
 */
export function resolvePdfExtractPropertiesUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-properties-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract custom metadata endpoint URL
 * Used to extract custom metadata from PDFs
 */
export function resolvePdfExtractCustomMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-custom-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract xmp metadata endpoint URL
 * Used to extract XMP metadata from PDFs
 */
export function resolvePdfExtractXmpMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-xmp-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract iptc metadata endpoint URL
 * Used to extract IPTC metadata from PDFs
 */
export function resolvePdfExtractIptcMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-iptc-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract exif metadata endpoint URL
 * Used to extract EXIF metadata from PDFs
 */
export function resolvePdfExtractExifMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-exif-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract dublin core metadata endpoint URL
 * Used to extract Dublin Core metadata from PDFs
 */
export function resolvePdfExtractDublinCoreMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-dublin-core-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract schema org metadata endpoint URL
 * Used to extract Schema.org metadata from PDFs
 */
export function resolvePdfExtractSchemaOrgMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-schema-org-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract opengraph metadata endpoint URL
 * Used to extract OpenGraph metadata from PDFs
 */
export function resolvePdfExtractOpenGraphMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-opengraph-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract twitter card metadata endpoint URL
 * Used to extract Twitter Card metadata from PDFs
 */
export function resolvePdfExtractTwitterCardMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-twitter-card-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract linkedin metadata endpoint URL
 * Used to extract LinkedIn metadata from PDFs
 */
export function resolvePdfExtractLinkedInMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-linkedin-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract facebook metadata endpoint URL
 * Used to extract Facebook metadata from PDFs
 */
export function resolvePdfExtractFacebookMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-facebook-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract google metadata endpoint URL
 * Used to extract Google metadata from PDFs
 */
export function resolvePdfExtractGoogleMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-google-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract microdata endpoint URL
 * Used to extract microdata from PDFs
 */
export function resolvePdfExtractMicrodataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-microdata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract rdfa endpoint URL
 * Used to extract RDFa from PDFs
 */
export function resolvePdfExtractRdfaUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-rdfa-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract json ld endpoint URL
 * Used to extract JSON-LD from PDFs
 */
export function resolvePdfExtractJsonLdUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-json-ld-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract microformat endpoint URL
 * Used to extract microformats from PDFs
 */
export function resolvePdfExtractMicroformatUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-microformat-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract canonical url endpoint URL
 * Used to extract canonical URLs from PDFs
 */
export function resolvePdfExtractCanonicalUrlUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-canonical-url-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract alternate url endpoint URL
 * Used to extract alternate URLs from PDFs
 */
export function resolvePdfExtractAlternateUrlUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-alternate-url-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract language endpoint URL
 * Used to extract language information from PDFs
 */
export function resolvePdfExtractLanguageUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-language-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract author endpoint URL
 * Used to extract author information from PDFs
 */
export function resolvePdfExtractAuthorUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-author-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract creator endpoint URL
 * Used to extract creator information from PDFs
 */
export function resolvePdfExtractCreatorUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-creator-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract producer endpoint URL
 * Used to extract producer information from PDFs
 */
export function resolvePdfExtractProducerUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-producer-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract creator tool endpoint URL
 * Used to extract creator tool information from PDFs
 */
export function resolvePdfExtractCreatorToolUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-creator-tool-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract creation date endpoint URL
 * Used to extract creation date from PDFs
 */
export function resolvePdfExtractCreationDateUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-creation-date-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract modification date endpoint URL
 * Used to extract modification date from PDFs
 */
export function resolvePdfExtractModificationDateUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-modification-date-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf version endpoint URL
 * Used to extract PDF version from PDFs
 */
export function resolvePdfExtractPdfVersionUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-version-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf producer endpoint URL
 * Used to extract PDF producer from PDFs
 */
export function resolvePdfExtractPdfProducerUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-producer-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf creator endpoint URL
 * Used to extract PDF creator from PDFs
 */
export function resolvePdfExtractPdfCreatorUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-creator-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf creation date endpoint URL
 * Used to extract PDF creation date from PDFs
 */
export function resolvePdfExtractPdfCreationDateUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-creation-date-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf modification date endpoint URL
 * Used to extract PDF modification date from PDFs
 */
export function resolvePdfExtractPdfModificationDateUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-modification-date-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf trap endpoint URL
 * Used to extract PDF trap information from PDFs
 */
export function resolvePdfExtractPdfTrapUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-trap-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf gts pdfx endpoint URL
 * Used to extract PDF/GTS-PDFX information from PDFs
 */
export function resolvePdfExtractPdfGtsPdfxUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-gts-pdfx-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf xmp metadata endpoint URL
 * Used to extract PDF/XMP metadata from PDFs
 */
export function resolvePdfExtractPdfXmpMetadataUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-xmp-metadata-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf a endpoint URL
 * Used to extract PDF/A information from PDFs
 */
export function resolvePdfExtractPdfAUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-a-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf ua endpoint URL
 * Used to extract PDF/UA information from PDFs
 */
export function resolvePdfExtractPdfUaUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-ua-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf e endpoint URL
 * Used to extract PDF/E information from PDFs
 */
export function resolvePdfExtractPdfEUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-e-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf vt endpoint URL
 * Used to extract PDF/VT information from PDFs
 */
export function resolvePdfExtractPdfVtUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-vt-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf x endpoint URL
 * Used to extract PDF/X information from PDFs
 */
export function resolvePdfExtractPdfXUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-x-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf xt endpoint URL
 * Used to extract PDF/XT information from PDFs
 */
export function resolvePdfExtractPdfXtUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-xt-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf sv endpoint URL
 * Used to extract PDF/SV information from PDFs
 */
export function resolvePdfExtractPdfSvUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-sv-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf r endpoint URL
 * Used to extract PDF/R information from PDFs
 */
export function resolvePdfExtractPdfRUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-r-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf pr endpoint URL
 * Used to extract PDF/PR information from PDFs
 */
export function resolvePdfExtractPdfPrUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-pr-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf prf endpoint URL
 * Used to extract PDF/PRF information from PDFs
 */
export function resolvePdfExtractPdfPrfUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-prf-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf prc endpoint URL
 * Used to extract PDF/PRC information from PDFs
 */
export function resolvePdfExtractPdfPrcUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-prc-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf prn endpoint URL
 * Used to extract PDF/PRN information from PDFs
 */
export function resolvePdfExtractPdfPrnUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-prn-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf prt endpoint URL
 * Used to extract PDF/PRT information from PDFs
 */
export function resolvePdfExtractPdfPrtUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-prt-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf prw endpoint URL
 * Used to extract PDF/PRW information from PDFs
 */
export function resolvePdfExtractPdfPrwUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-prw-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf prx endpoint URL
 * Used to extract PDF/PRX information from PDFs
 */
export function resolvePdfExtractPdfPrxUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-prx-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf prz endpoint URL
 * Used to extract PDF/PRZ information from PDFs
 */
export function resolvePdfExtractPdfPrzUrl(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-prz-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf pr2 endpoint URL
 * Used to extract PDF/PR2 information from PDFs
 */
export function resolvePdfExtractPdfPr2Url(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-pr2-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf pr3 endpoint URL
 * Used to extract PDF/PR3 information from PDFs
 */
export function resolvePdfExtractPdfPr3Url(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-pr3-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf pr4 endpoint URL
 * Used to extract PDF/PR4 information from PDFs
 */
export function resolvePdfExtractPdfPr4Url(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-pr4-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf pr5 endpoint URL
 * Used to extract PDF/PR5 information from PDFs
 */
export function resolvePdfExtractPdfPr5Url(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-pr5-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf pr6 endpoint URL
 * Used to extract PDF/PR6 information from PDFs
 */
export function resolvePdfExtractPdfPr6Url(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-pr6-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf pr7 endpoint URL
 * Used to extract PDF/PR7 information from PDFs
 */
export function resolvePdfExtractPdfPr7Url(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-pr7-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf pr8 endpoint URL
 * Used to extract PDF/PR8 information from PDFs
 */
export function resolvePdfExtractPdfPr8Url(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-pr8-pdf/${encodeURIComponent(pdfId)}`;
}

/**
 * Resolve the complete PDF extract pdf pr9 endpoint URL
 * Used to extract PDF/PR9 information from PDFs
 */
export function resolvePdfExtractPdfPr9Url(pdfId: string): string {
  const baseUrl = resolvePdfServiceBaseUrl();
  return `${baseUrl}/extract-pdf-pr9-pdf/${encodeURIComponent(pdfId)}`;
}
