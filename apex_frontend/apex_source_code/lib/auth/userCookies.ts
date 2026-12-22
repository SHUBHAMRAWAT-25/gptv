/**
 * Encrypted cookie storage for symbol and department.
 * Replaces localStorage for these values so they persist across page refresh.
 */

// Type declarations for browser globals
declare const window: {
  encodeURIComponent: (str: string) => string;
  decodeURIComponent: (str: string) => string;
  document: {
    cookie: string;
  };
  Date: new () => {
    setDate: (days: number) => void;
    toUTCString: () => string;
  };
  Promise: {
    all: <T>(values: Promise<T>[]) => Promise<T[]>;
    resolve: <T>(value: T | PromiseLike<T>) => Promise<T>;
    reject: (reason?: any) => Promise<never>;
  };
} | undefined;

declare const document: {
  cookie: string;
} | undefined;


import { encryptPassword } from "@/lib/auth/encrypt";
import { decryptInBrowser } from "./decryptClient";

/**
 * Simple cookie utility using document.cookie
 * Replaces js-cookie dependency
 */
const Cookies = {
  set: (name: string, value: string, options: any = {}): void => {
    if (!window || !document) return;

    let cookieString = `${window.encodeURIComponent(name)}=${window.encodeURIComponent(value)}`;

    if (options.path) {
      cookieString += `;path=${options.path}`;
    }

    if (options.sameSite) {
      cookieString += `;SameSite=${options.sameSite}`;
    }

    if (options.secure) {
      cookieString += ';Secure';
    }

    if (options.expires) {
      const date = new (window as any).Date();
      date.setDate(date.getDate() + options.expires);
      cookieString += `;expires=${date.toUTCString()}`;
    }

    document.cookie = cookieString;
  },

  get: (name: string): string | null => {
    if (!window || !document) return null;

    const cookies = (document.cookie as any).split(';');
    for (let cookie of cookies) {
      const [cookieName, cookieValue] = (cookie.trim() as any).split('=');
      if (window.decodeURIComponent(cookieName) === name) {
        return window.decodeURIComponent(cookieValue);
      }
    }
    return null;
  },

  remove: (name: string, options: any = {}): void => {
    if (!window || !document) return;

    Cookies.set(name, '', {
      ...options,
      expires: -1
    });
  }
};

export const COOKIE_SYMBOL = "_ga_9R2W7Y5P1X";
export const COOKIE_DEPARTMENT = "_ga_X6C3F9L2P0";

function isHttpsBrowser(): boolean {
  if (typeof window === "undefined") return false;
  return (window as any).location?.protocol === "https:";
}

function getCookieOptions() {
  return {
    path: "/",
    // httpOnly: true,
    sameSite: "strict" as const,
    secure: isHttpsBrowser(),
    expires: 7, // days
  };
}

/**
 * Set symbol and department in encrypted cookies (client-only).
 * Call after successful OTP verification on login.
 */
export async function setSymbolDepartment(
  symbol: string,
  department: string
): Promise<void> { // eslint-disable-line @typescript-eslint/no-misused-promises
  if (typeof window === "undefined") return;
  const [encSymbol, encDept] = await Promise.all([
    encryptPassword(symbol),
    encryptPassword(department),
  ]);
  const options = getCookieOptions();
  Cookies.set(COOKIE_SYMBOL, encSymbol, options);
  Cookies.set(COOKIE_DEPARTMENT, encDept, options);
}

/**
 * Get decrypted symbol from cookie (client-only). Returns null if missing or invalid.
 */
export async function getSymbolAsync(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const r = Cookies.get(COOKIE_SYMBOL);
  if (!r) return null;
  try {
    return await decryptInBrowser(r);
  } catch {
    return null;
  }
}

/**
 * Get decrypted department from cookie (client-only). Returns null if missing or invalid.
 */
export async function getDepartmentAsync(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const r = Cookies.get(COOKIE_DEPARTMENT);
  if (!r) return null;
  try {
    return await decryptInBrowser(r);
  } catch {
    return null;
  }
}

/**
 * Clear symbol and department cookies (client-only). Call on logout.
 */
export function clearSymbolDepartment(): void {

  if (typeof window === "undefined") return;

  fetch("/api/auth/ldap/logout", {
    method: "POST",
    credentials: "include",
  });

  const removeOptions = {
    path: "/",
    sameSite: "strict" as const,
    secure: isHttpsBrowser(),
  };
  Cookies.remove(COOKIE_SYMBOL, removeOptions);
  Cookies.remove(COOKIE_DEPARTMENT, removeOptions);

}
