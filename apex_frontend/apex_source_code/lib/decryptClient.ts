/**
 * Client-side (browser) decryption for AES-GCM.
 * Matches the format produced by lib/encrypt.ts (iv + ciphertext+tag, base64).
 * Uses Web Crypto API so it only runs in the browser.
 */
export async function decryptInBrowser(encryptedBase64: string): Promise<string> {
  if (typeof window === "undefined") {
    throw new Error("decryptInBrowser can only run in the browser");
  }

  const keyHex = process.env.NEXT_PUBLIC_ENCRYPTION_KEY;
  if (!keyHex) throw new Error("Decryption key not found");

  const binary = atob(encryptedBase64);
  const combined = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    combined[i] = binary.charCodeAt(i);
  }

  const iv = combined.slice(0, 12);
  const ciphertextWithTag = combined.slice(12);

  const keyBytes = new Uint8Array(
    keyHex.match(/.{1,2}/g)!.map((byte) => parseInt(byte, 16))
  );

  const cryptoKey = await crypto.subtle.importKey(
    "raw",
    keyBytes,
    { name: "AES-GCM" },
    false,
    ["decrypt"]
  );

  const decrypted = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv },
    cryptoKey,
    ciphertextWithTag
  );

  return new TextDecoder().decode(decrypted);
}
