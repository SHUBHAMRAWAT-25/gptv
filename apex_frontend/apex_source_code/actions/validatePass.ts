"use server";

import { cookies, headers } from 'next/headers';
import { getValidTokenServer } from "./getValidTokenServer";
import { decryptPassword } from "@/lib/decrypt";
import { API_PATHS } from "@/lib/constants/constants";
import { shouldUseSecureCookiesFromHeaders } from "@/lib/cookie-security";
const GAAT3 = '___ga_at3';
export async function loginServer({
    mobileNumber,
    psswrd,
}: {
    mobileNumber: string;
    psswrd: string;
}) {
    try {
        const dPswrd = decryptPassword(psswrd);        

        const response = await fetch(API_PATHS.getLogin, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify({
                symbol: mobileNumber,
                psswrd: dPswrd,
                deviceId: "",
            }),
        });

        if (!response.ok) {
            const responseData = await response.json();
            if (responseData?.message === 'User cannot login more than 2 systems') {
                return {
                    success: false,
                    error: responseData.message,
                    status: 501
                };
            } else {
                return {
                    success: false,
                    error: responseData.message,
                    status: 401
                };
            }
        }

        const responseData = await response.json();

        // Set cookie directly using cookies() from next/headers (async in Next 15+)
        (await cookies()).set("_ga_1C8F9J2Q4A", responseData?.data?.token, {
            httpOnly: true,
            secure: shouldUseSecureCookiesFromHeaders(await headers()),
            sameSite: "strict",
            path: "/",
        });

        // Return plain object instead of NextResponse
        return {
            success: true,
            data: responseData
        };

    } catch (error: any) {
        return {
            success: false,
            message: error.message || "Login failed",
        };
    }
}
