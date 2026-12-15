import { NextRequest, NextResponse } from "next/server";
import { getLdapUserFromRequest } from "@/ldap/session";
import { publicLdapUser } from "@/ldap/map-user";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const user = await getLdapUserFromRequest(request);
  if (!user) {
    // Return 200 OK with null user instead of 401 to avoid console errors
    // This is the expected behavior when not logged in
    return NextResponse.json({ user: null });
  }
  return NextResponse.json({ user: publicLdapUser(user) });
}