import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { parse } from "node:url";
import { createRequire } from "node:module";
import next from "next";

type UploadMiddleware = (
  req: IncomingMessage,
  res: ServerResponse,
  callback: () => void
) => void;

interface BodyParser {
  json(options: { limit: string }): UploadMiddleware;
  raw(options: { limit: string; type: string }): UploadMiddleware;
}

// body-parser is not a declared dependency. Keep the require dynamic so
// typecheck does not depend on a package this custom server may not have.
const require = createRequire(import.meta.url);
const bodyParser = require("body-parser") as BodyParser;

const dev = process.env.NODE_ENV !== "production";
const app = next({ dev });
const handle = app.getRequestHandler();

const MAX_UPLOAD_SIZE = "500mb"; // Match backend's MAX_UPLOAD_BYTES

app.prepare().then(() => {
  createServer(async (req, res) => {
    const parsedUrl = parse(req.url ?? "", true);

    if (
      req.method === "POST" &&
      (parsedUrl.pathname?.includes("/api/upload") ||
        parsedUrl.pathname?.includes("/infra/uploadfile"))
    ) {
      bodyParser.json({ limit: MAX_UPLOAD_SIZE })(req, res, () => {
        bodyParser.raw({ limit: MAX_UPLOAD_SIZE, type: "*/*" })(req, res, () => {
          handle(req, res, parsedUrl);
        });
      });
      return;
    }

    handle(req, res, parsedUrl);
  }).listen(3000, () => {
    console.log("> Ready on http://localhost:3000");
  });
});
