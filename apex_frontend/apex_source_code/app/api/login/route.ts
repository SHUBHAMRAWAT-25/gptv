export async function GET() {
  return new Response(
    JSON.stringify({
      success: false,
      message: "SAML login has been removed from this build.",
    }),
    {
      status: 410,
      headers: { "Content-Type": "application/json" },
    },
  );
}
