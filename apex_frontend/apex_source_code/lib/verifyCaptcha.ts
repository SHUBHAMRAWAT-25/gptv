export async function verifyCaptchaToken(token: string): Promise<boolean> {
    try {
      const res = await fetch("/api/verify-captcha", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token }),
      });
  
      const data = await res.json();
  
      return data.success;
    } catch (error) {
      console.error("Captcha verification failed:", error);
      return false;
    }
  }
