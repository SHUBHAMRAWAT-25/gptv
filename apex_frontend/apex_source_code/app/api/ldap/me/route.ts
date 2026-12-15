import { NextRequest, NextResponse } from "next/server";
import { getLdapUserFromRequest } from "@/ldap/session";
import { publicLdapUser } from "@/ldap/map-user";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const user = await getLdapUserFromRequest(request);
  if (!user) {
    return NextResponse.json({ error: "Not authenticated." }, { status: 401 });
  }
  return NextResponse.json({ user: publicLdapUser(user) });
}