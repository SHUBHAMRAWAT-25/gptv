"use server";

import { API_PATHS } from "@/lib/constants/constants";
import { cookies, headers } from "next/headers"; // for server-side cookie manipulation
import { shouldUseSecureCookiesFromHeaders } from "@/lib/cookie-security";

export const getRefreshToken = async () => {
  try {
    // Use fetch directly instead of apiClient
    const response = await fetch(API_PATHS.getLogin, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({}),
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      throw new Error(errorData.message || "Failed to refresh token");
    }

    const apiResponse = await response.json();

    // Extract data directly
    const { token, userName, department } = apiResponse?.data || {};

    // Set cookie on server (async in Next 15+)
    (await cookies()).set({
      name: "_ga_1C8F9J2Q4A",
      value: token,
      httpOnly: true,
      secure: shouldUseSecureCookiesFromHeaders(await headers()),
      sameSite: "strict",
      path: "/",
    });

    // Return data to client
    return { success: true, data: { userName, department, token } };
  } catch (error: any) {
    console.error("Error fetching token:", error);
    return { success: false, error: error.message };
  }
}