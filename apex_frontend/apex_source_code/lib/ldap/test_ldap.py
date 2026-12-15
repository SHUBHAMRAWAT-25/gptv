#!/usr/bin/env python3
"""
LDAP Authentication Diagnostic Script

Tests LDAP authentication against the NSE LDAP server and, when the bind
fails, runs a directory search to discover the user's real DN, account
state, and the exact Windows NT status code behind the failure.

Why this exists:
    Active Directory returns the generic "invalidCredentials" (LDAP 49) for
    *any* failed bind. It deliberately does not tell you whether the problem
    is a wrong password, a non-existent user, a locked account, or a disabled
    account. This script surfaces the real reason by:
      1. Parsing the Windows NT status code embedded in the AD error message.
      2. Searching the directory (anonymous or a read-only service account)
         to find the user's actual DN / sAMAccountName / UPN / account flags.

Usage:
    python test_ldap.py <username> <password>
    python test_ldap.py <username> <password> --search-user <svc> --search-pass <svcpass>

Notes:
    - Passing the password on the command line exposes it in the shell history
      and the process list. For anything beyond a quick test, prefer a
      read-only service account or an interactive prompt.
    - The search diagnostic needs either anonymous bind to be allowed, or a
      read-only service account via --search-user / --search-pass.
"""

import sys
import re
import ssl
import argparse
import ldap3
from ldap3 import Server, Connection, ALL, Tls


# Windows NT status codes that Active Directory embeds in the bind error
# message ("... data XXX, vYYYY"). These reveal the *real* reason a bind
# failed, which the generic "invalidCredentials" (LDAP 49) hides.
NT_STATUS = {
    "525": "User not found (account does not exist)",
    "526": "User not allowed to logon at this time of day",
    "52e": "Bad password (password is incorrect)",
    "530": "User not logged on at this workstation",
    "531": "User account has expired",
    "532": "User account is disabled",
    "533": "User account is locked out",
    "537": "Password change required",
    "701": "User password has expired",
    "773": "User must change password at next logon",
}

SEARCH_ATTRIBUTES = [
    "uid", "cn", "mail", "givenName", "sn", "displayName",
    "sAMAccountName", "userPrincipalName", "memberOf", "title",
    "department", "telephoneNumber", "mobile", "employeeNumber",
    "employeeID", "ou", "userAccountControl", "lockoutTime",
    "pwdLastSet", "whenCreated",
]


def get_server_config():
    """Get LDAP server configuration (defaults for the NSE environment)."""
    return {
        "server": "rootdc01.nseroot.com",
        "port": 636,
        "use_ssl": True,
        "alternate_server": "rootdc02.nseroot.com",
        "alternate_port": 636,
        "base_dn": "DC=NSEROOT,DC=COM",
        "domain": "nseroot.com",
    }


def make_server(host, port, use_ssl):
    """Build an ldap3 Server object with the right TLS settings."""
    if use_ssl:
        tls = Tls(validate=ssl.CERT_NONE, version=ssl.PROTOCOL_TLSv1_2)
        return Server(host, port=port, use_ssl=True, tls=tls, get_info=ALL)
    return Server(host, port=port, use_ssl=False, get_info=ALL)


def escape_ldap_filter(value: str) -> str:
    """Escape special characters in LDAP filter values."""
    escapes = {
        "\\": "\\5c",
        "*": "\\2a",
        "(": "\\28",
        ")": "\\29",
        "\0": "\\00",
    }
    result = value
    for char, escape in escapes.items():
        result = result.replace(char, escape)
    return result


def build_bind_dns(username: str, config: dict) -> list:
    """Build possible bind DNs for the username."""
    uid = username
    base = config["base_dn"]
    domain = config["domain"]
    domain_upper = domain.upper()

    # For Active Directory, try these patterns:
    # 1. UPN format (username@domain.com)
    # 2. DOMAIN\username format
    # 3. Just username (sometimes works with default domain)
    patterns = [
        f"{uid}@{domain}",           # UPN format
        f"{domain_upper}\\{uid}",    # DOMAIN\username format
        f"{uid}",                    # bare sAMAccountName
    ]

    # Add DN patterns as fallback
    dn_patterns = [
        f"CN={uid},{base}",
        f"CN={uid},OU=Users,{base}",
        f"CN={uid},OU=People,{base}",
        f"CN={uid},OU=Accounts,{base}",
        f"CN={uid},OU=Staff,{base}",
        f"CN={uid},OU=Employees,{base}",
        f"CN={uid},OU=Contractors,{base}",
        f"CN={uid},OU=ServiceAccounts,{base}",
        f"CN={uid},OU=Groups,{base}",
        f"CN={uid},CN=Users,{base}",
        f"sAMAccountName={uid},{base}",
    ]
    patterns.extend(dn_patterns)

    # Remove duplicates while preserving order
    seen = set()
    result = []
    for pattern in patterns:
        if pattern not in seen:
            seen.add(pattern)
            result.append(pattern)
    return result


def build_search_filters(username: str, config: dict) -> list:
    """Build search filters for finding the user."""
    escaped = escape_ldap_filter(username)
    domain = escape_ldap_filter(config["domain"])
    filters = [
        f"(sAMAccountName={escaped})",
        f"(userPrincipalName={escaped}@{domain})",
        f"(uid={escaped})",
        f"(cn={escaped})",
        f"(mail={escaped})",
    ]
    return [f for f in filters if f]


def parse_nt_status(errorMessage):
    """Extract the Windows NT status code from an AD bind error message.

    AD messages look like:
        80090308: LdapErr: DSID-0C09042A, comment: AcceptSecurityContext
        error, data 52e, v1db1
    The "data XXX" token is the NT status that tells us the real reason.

    Returns (code, meaning) or (None, None).
    """
    if not errorMessage:
        return None, None
    m = re.search(r"data\s+([0-9a-fA-F]{3,4})\b", errorMessage)
    if m:
        code = m.group(1)
        return code, NT_STATUS.get(code, "Unknown NT status")
    return None, None


def decode_uac(uac: int) -> str:
    """Decode the userAccountControl bit flags into human-readable text."""
    flags = []
    if uac & 0x2:
        flags.append("DISABLED")
    if uac & 0x1:
        flags.append("PASSWORD_NOT_REQUIRED")
    if uac & 0x200:
        flags.append("NORMAL_ACCOUNT")
    if uac & 0x1000:
        flags.append("TRUSTED_FOR_DELEGATION")
    if uac & 0x20000:
        flags.append("DONT_EXPIRE_PASSWORD")
    if uac & 0x40000:
        flags.append("MNS_LOGON_ACCOUNT")
    if uac & 0x100000:
        flags.append("SERVER_TRUST_ACCOUNT")
    if uac & 0x200000:
        flags.append("WORKSTATION_TRUST_ACCOUNT")
    if uac & 0x1000000:
        flags.append("USE_DES_KEY_ONLY")
    if uac & 0x2000000:
        flags.append("DONT_REQ_PREAUTH")
    if uac & 0x4000000:
        flags.append("PASSWORD_EXPIRED")
    if uac & 0x8000000:
        flags.append("TRUSTED_TO_AUTH_FOR_DELEGATION")
    return ", ".join(flags) if flags else "UNKNOWN"


def mask_password(pw: str) -> str:
    """Mask a password for safe display (first + last char only)."""
    if len(pw) <= 2:
        return "*" * len(pw)
    return pw[0] + "*" * (len(pw) - 2) + pw[-1]


def attempt_bind(server, dn, password):
    """Perform a single bind and return a detailed result dict.

    Uses auto_bind=False so a failed bind does not raise; instead we read
    conn.result to get the resultCode, description, and the full errorMessage
    (which carries the Windows NT status code).
    """
    conn = Connection(server, user=dn, password=password, auto_bind=False, read_only=True)
    try:
        ok = conn.bind()
        result = conn.result or {}
        return {
            "success": bool(ok),
            "resultCode": result.get("resultCode"),
            "description": result.get("description"),
            "errorMessage": result.get("errorMessage"),
        }
    except Exception as e:
        return {
            "success": False,
            "resultCode": None,
            "description": str(e),
            "errorMessage": str(e),
        }
    finally:
        try:
            conn.unbind()
        except Exception:
            pass


def search_for_user(server, config, username, svc_user=None, svc_pass=None):
    """Search the directory to discover the user's real DN and account state.

    This is the definitive diagnostic: it tells us whether the account exists,
    what its real sAMAccountName / UPN / DN are, and whether it is disabled or
    locked. Requires anonymous bind or a read-only service account.
    """
    if svc_user:
        bind_user, bind_pass, label = svc_user, svc_pass, f"service account '{svc_user}'"
    else:
        bind_user, bind_pass, label = None, None, "anonymous"

    print(f"\n{'='*60}")
    print(f"[SEARCH DIAGNOSTIC] Locating user via {label} bind")
    print(f"{'='*60}")

    try:
        conn = Connection(server, user=bind_user, password=bind_pass, auto_bind=True, read_only=True)
    except Exception as e:
        print(f"[SEARCH] Bind for search failed: {e}")
        print("[SEARCH] Anonymous/service search may be disabled on this AD.")
        print("[SEARCH] Re-run with a read-only service account:")
        print("         python test_ldap.py <user> <pass> --search-user <svc> --search-pass <svcpass>")
        return None

    if not conn.bound:
        print(f"[SEARCH] Search bind did not succeed (result: {conn.result}).")
        return None

    print(f"[SEARCH] Bound for search. Searching base DN: {config['base_dn']}")
    filters = build_search_filters(username, config)
    for f in filters:
        try:
            conn.search(config["base_dn"], f, search_scope=ldap3.SUBTREE, attributes=SEARCH_ATTRIBUTES)
            if conn.entries:
                entry = conn.entries[0]
                print(f"\n[SEARCH] FOUND user with filter: {f}")
                print(f"  entry_dn: {entry.entry_dn}")
                for attr in SEARCH_ATTRIBUTES:
                    if hasattr(entry, attr):
                        val = getattr(entry, attr)
                        if val not in (None, ""):
                            print(f"  {attr}: {val}")
                if hasattr(entry, "userAccountControl"):
                    try:
                        uac = int(entry.userAccountControl)
                        print(f"  => account state: {decode_uac(uac)}")
                    except Exception:
                        pass
                if hasattr(entry, "lockoutTime"):
                    try:
                        lt = int(entry.lockoutTime)
                        print(f"  => lockout: {'LOCKED' if lt > 0 else 'not locked'}")
                    except Exception:
                        pass
                return entry
            else:
                print(f"[SEARCH] No entries for filter: {f}")
        except Exception as e:
            print(f"[SEARCH] Filter {f} failed: {e}")
            continue

    print("\n[SEARCH] User NOT found via any filter.")
    return None


def test_ldap_connection(config: dict, username: str, password: str) -> dict:
    """Test LDAP connection and authentication with detailed diagnostics."""
    results = {
        "success": False,
        "message": "",
        "user_info": None,
        "attempts": [],
    }

    servers_to_try = [
        (config["server"], config["port"]),
        (config["alternate_server"], config["alternate_port"]),
    ]

    for server_host, server_port in servers_to_try:
        attempt = {
            "server": f"{server_host}:{server_port}",
            "status": "skipped",
            "error": None,
        }

        print(f"\n{'='*60}")
        print(f"[TESTING SERVER] {server_host}:{server_port}")
        print(f"{'='*60}")

        try:
            server = make_server(server_host, server_port, config["use_ssl"])

            bind_dns = build_bind_dns(username, config)
            bound_dn = None
            last_error = None

            print(f"\n[DEBUG] Testing {len(bind_dns)} bind patterns:")
            for i, dn in enumerate(bind_dns, 1):
                print(f"  [{i}/{len(bind_dns)}] {dn}")

            for dn in bind_dns:
                print(f"[DEBUG] Attempting bind with: {dn}")
                res = attempt_bind(server, dn, password)
                if res["success"]:
                    bound_dn = dn
                    attempt["status"] = "bound"
                    attempt["bound_dn"] = dn
                    print(f"\n[SUCCESS] Bound successfully with DN: {dn}")
                    break
                else:
                    last_error = res
                    code, meaning = parse_nt_status(res["errorMessage"])
                    code_str = f"  [NT 0x{code}: {meaning}]" if code else ""
                    print(f"  [FAIL] {res['description']}{code_str}")
                    if res["errorMessage"]:
                        print(f"         {res['errorMessage']}")
                    continue

            if not bound_dn:
                attempt["status"] = "failed"
                code, meaning = (
                    parse_nt_status(last_error["errorMessage"]) if last_error else (None, None)
                )
                attempt["error"] = "Invalid credentials or DN not found" + (
                    f"  [NT 0x{code}: {meaning}]" if code else ""
                )
                results["attempts"].append(attempt)
                continue

            # Search for user attributes using a fresh bound connection
            print(f"[DEBUG] Searching for user attributes...")
            search_filters = build_search_filters(username, config)
            user_entry = None

            try:
                conn = Connection(server, user=bound_dn, password=password, auto_bind=True, read_only=True)
            except Exception as e:
                print(f"[DEBUG] Could not re-bind for attribute search: {e}")
                conn = None

            if conn:
                for filter_str in search_filters:
                    try:
                        print(f"[DEBUG] Searching with filter: {filter_str}")
                        conn.search(
                            search_base=config["base_dn"],
                            search_filter=filter_str,
                            search_scope=ldap3.SUBTREE,
                            attributes=SEARCH_ATTRIBUTES,
                        )
                        if conn.entries:
                            user_entry = conn.entries[0]
                            print(f"[DEBUG] Found user entry: {user_entry.entry_dn}")
                            break
                        else:
                            print(f"[DEBUG] No entries found for filter: {filter_str}")
                    except Exception as e:
                        print(f"[DEBUG] Search failed for filter {filter_str}: {str(e)}")
                        continue

            user_info = {
                "username": username,
                "email": str(user_entry.mail) if user_entry and hasattr(user_entry, "mail") else "",
                "first_name": str(user_entry.givenName) if user_entry and hasattr(user_entry, "givenName") else "",
                "last_name": str(user_entry.sn) if user_entry and hasattr(user_entry, "sn") else "",
                "display_name": str(user_entry.displayName) if user_entry and hasattr(user_entry, "displayName") else "",
                "dn": bound_dn,
                "department": str(user_entry.department) if user_entry and hasattr(user_entry, "department") else "",
                "title": str(user_entry.title) if user_entry and hasattr(user_entry, "title") else "",
                "telephone": str(user_entry.telephoneNumber) if user_entry and hasattr(user_entry, "telephoneNumber") else "",
                "groups": [str(g) for g in getattr(user_entry, "memberOf", [])] if user_entry else [],
            }

            results["success"] = True
            results["message"] = f"LDAP authentication successful for {username}"
            results["user_info"] = user_info
            results["attempts"].append(attempt)
            break

        except Exception as e:
            attempt["status"] = "failed"
            attempt["error"] = f"Connection failed: {str(e)}"
            results["attempts"].append(attempt)

    return results


def print_results(results: dict):
    """Print test results in a formatted way."""
    print("\n" + "=" * 60)
    print("LDAP Authentication Test Results")
    print("=" * 60)

    if results["success"]:
        print("\n[SUCCESS] Authentication successful!")
        print(f"\nMessage: {results['message']}")
        print("\nUser Information:")
        user = results["user_info"]
        for key, value in user.items():
            if isinstance(value, list):
                print(f"  {key}:")
                for item in value:
                    print(f"    - {item}")
            else:
                print(f"  {key}: {value}")
    else:
        print("\n[FAILED] Authentication failed!")
        print(f"\nMessage: {results['message']}")

    print("\nConnection Attempts:")
    for attempt in results["attempts"]:
        status_icon = "[OK]" if attempt["status"] == "bound" else "[FAIL]"
        print(f"  {status_icon} {attempt['server']}")
        if attempt.get("bound_dn"):
            print(f"       Bound DN: {attempt['bound_dn']}")
        if attempt.get("error"):
            print(f"       Error: {attempt['error']}")

    print("\n" + "=" * 60)


def parse_args():
    parser = argparse.ArgumentParser(description="LDAP authentication diagnostic")
    parser.add_argument("username", help="Username to test")
    parser.add_argument("password", help="Password to test")
    parser.add_argument(
        "--search-user",
        help="Read-only service account for the search diagnostic (optional)",
    )
    parser.add_argument(
        "--search-pass",
        help="Password for the search service account (optional)",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    username = args.username
    password = args.password

    config = get_server_config()
    print(f"Testing LDAP connection to {config['server']}:{config['port']}")
    print(f"Base DN: {config['base_dn']}")
    print(f"Domain: {config['domain']}")
    print(f"Username: {username}")
    print(f"Password: {mask_password(password)} (length {len(password)})")

    results = test_ldap_connection(config, username, password)
    print_results(results)

    if not results["success"]:
        print("\n" + "=" * 60)
        print("DIAGNOSTIC: searching the directory for the user")
        print("=" * 60)
        print("This determines whether the account exists, its real DN, and")
        print("whether it is disabled/locked. It needs anonymous bind or a")
        print("read-only service account.")
        for server_host, server_port in [
            (config["server"], config["port"]),
            (config["alternate_server"], config["alternate_port"]),
        ]:
            server = make_server(server_host, server_port, config["use_ssl"])
            search_for_user(server, config, username, args.search_user, args.search_pass)

    sys.exit(0 if results["success"] else 1)


if __name__ == "__main__":
    main()
