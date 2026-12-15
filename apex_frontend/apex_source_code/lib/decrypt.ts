import crypto from 'crypto';
 
export function decryptPassword(encryptedBase64: string): string {
  const keyHex = process.env.ENCRYPTION_KEY || process.env.NEXT_PUBLIC_ENCRYPTION_KEY;
  if (!keyHex) throw new Error('Decryption key not found');
 
  const combined = Buffer.from(encryptedBase64, 'base64');
  const iv = combined.slice(0, 12); // First 12 bytes
  const authTag = combined.slice(combined.length - 16); // Last 16 bytes
  const encryptedText = combined.slice(12, combined.length - 16); // Middle part
 
  const deer = crypto.createDecipheriv('aes-256-gcm', Buffer.from(keyHex, 'hex'), iv);
  deer.setAuthTag(authTag);
 
  const decrypted = Buffer.concat([
    deer.update(encryptedText),
    deer.final()
  ]);
 
  return decrypted.toString();
}