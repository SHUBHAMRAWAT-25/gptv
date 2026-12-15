"use client";

import { useEffect } from "react";

declare global {
  interface Window {
    grecaptcha: any;
  }
}

export const RecaptchaLoader = () => {
  useEffect(() => {
    const siteKey = process.env.NEXT_PUBLIC_RECAPTCHA_SITE_KEY;

    if (!siteKey) {
      console.error("reCAPTCHA site key is not configured");
      return;
    }

    // Load reCAPTCHA script
    const script = document.createElement("script");
    script.src = `https://www.google.com/recaptcha/api.js?render=${siteKey}`;
    script.async = true;
    script.defer = true;
    script.onload = () => {
      console.log("reCAPTCHA script loaded successfully");
    };
    script.onerror = () => {
      console.error("Failed to load reCAPTCHA script");
    };

    document.body.appendChild(script);

    return () => {
      document.body.removeChild(script);
    };
  }, []);

  return null;
};