/**
 * Decides which incoming files can be attached to a chat message.
 *
 * Pure (no React / DOM) so it can be unit-tested directly.
 */

export interface FileIdentity {
  name: string;
  size: number;
  lastModified: number;
}

export interface AttachmentSelection<T extends FileIdentity> {
  /** Files to add, in the order they were given. */
  accepted: T[];
  /** Files skipped because the same file is already attached (or repeated in the batch). */
  duplicates: T[];
  /** Files skipped because the attachment limit would be exceeded. */
  overLimit: T[];
}

function fileKey(f: FileIdentity): string {
  return `${f.name}::${f.size}::${f.lastModified}`;
}

export function selectAttachments<T extends FileIdentity>(
  existing: readonly FileIdentity[],
  incoming: readonly T[],
  maxFiles: number
): AttachmentSelection<T> {
  const seen = new Set(existing.map(fileKey));
  const freeSlots = Math.max(0, maxFiles - existing.length);

  const accepted: T[] = [];
  const duplicates: T[] = [];
  const overLimit: T[] = [];

  for (const file of incoming) {
    const key = fileKey(file);
    if (seen.has(key)) {
      duplicates.push(file);
      continue;
    }
    if (accepted.length >= freeSlots) {
      overLimit.push(file);
      continue;
    }
    seen.add(key);
    accepted.push(file);
  }

  return { accepted, duplicates, overLimit };
}
