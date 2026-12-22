export async function encryptPassword(plainBase64: string): Promise<string> {
    const keyHex = process.env.NEXT_PUBLIC_ENCRYPTION_KEY;

    if (!keyHex) throw new Error('Encryption key not found');
 
    const enc = new TextEncoder();
    const keyBytes = Uint8Array.from(Buffer.from(keyHex, 'hex'));
    const iv = crypto.getRandomValues(new Uint8Array(12));
 
    const cryptoKey = await crypto.subtle.importKey(
      'raw',
      keyBytes,
      { name: 'AES-GCM' },
      false,
      ['encrypt']
    );
 
    const encrypted = await crypto.subtle.encrypt(
      { name: 'AES-GCM', iv },
      cryptoKey,
      enc.encode(plainBase64)
    );
 
    const encryptedBytes = new Uint8Array(encrypted);
 
    // Combine iv + encrypted + authTag (authTag is part of encryptedBytes in Web Crypto)
    const combined:any = new Uint8Array(iv.length + encryptedBytes.length);
    combined.set(iv);
    combined.set(encryptedBytes, iv.length);
 
    return btoa(String.fromCharCode(...combined)); // base64 encode
  }