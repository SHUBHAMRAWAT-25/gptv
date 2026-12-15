export class MissingEnvError extends Error {
  readonly envNames: readonly string[];

  constructor(envNames: readonly string[]) {
    const label =
      envNames.length === 1 ? envNames[0] : `one of ${envNames.join(", ")}`;
    super(`Missing required environment variable: ${label}`);
    this.name = "MissingEnvError";
    this.envNames = envNames;
  }
}

export function requireEnv(name: string): string {
  const value = process.env[name]?.trim();
  if (!value) throw new MissingEnvError([name]);
  return value;
}

export function trimTrailingSlashes(url: string): string {
  return url.replace(/\/+$/, "");
}
