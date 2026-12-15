// Type declaration for reCAPTCHA
declare const window: {
  grecaptcha?: {
    execute: (siteKey: string, options: { action: string }) => any;
  };
} | undefined;

export async function executeRecaptcha(action: string): Promise<any> {
  if (typeof window === "undefined" || typeof window.grecaptcha === "undefined") {
    console.error("reCAPTCHA not loaded.");
    return null;
  }
 
  try {
    const token = await window.grecaptcha.execute(
      process.env.NEXT_PUBLIC_RECAPTCHA_SITE_KEY!,
      { action }
    );
 
    return token;
  } catch (error) {
    console.error("Failed to execute reCAPTCHA:", error);
    return null;
  }
}