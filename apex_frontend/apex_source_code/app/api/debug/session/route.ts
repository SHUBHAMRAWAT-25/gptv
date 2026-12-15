import { getLdapUserFromRequest } from "@/ldap/session";
import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";

export async function GET(request: NextRequest) {
  const ldapUser = await getLdapUserFromRequest(request);
  const cookieList = (await cookies()).getAll();

  return NextResponse.json({
    ldapUser: ldapUser || null,
    cookies: cookieList.map(c => ({
      name: c.name,
      value: c.value
    }))
  });
}