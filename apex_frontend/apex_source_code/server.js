const { createServer } = require('http');
const { parse } = require('url');
const next = require('next');
const bodyParser = require('body-parser');

const dev = process.env.NODE_ENV !== 'production';
const app = next({ dev });
const handle = app.getRequestHandler();

const MAX_UPLOAD_SIZE = '500mb'; // Match backend's MAX_UPLOAD_BYTES

app.prepare().then(() => {
  createServer(async (req, res) => {
    // Parse the URL
    const parsedUrl = parse(req.url, true);

    // Handle file uploads with increased size limit
    if (req.method === 'POST' && (parsedUrl.pathname.includes('/api/upload') || parsedUrl.pathname.includes('/infra/uploadfile'))) {
      // Use body-parser with increased size limit
      bodyParser.json({ limit: MAX_UPLOAD_SIZE })(req, res, () => {
        // If JSON parsing fails, try multipart
        bodyParser.raw({ limit: MAX_UPLOAD_SIZE, type: '*/*' })(req, res, () => {
          handle(req, res, parsedUrl);
        });
      });
      return;
    }

    // Handle all other requests
    handle(req, res, parsedUrl);
  }).listen(3000, (err) => {
    if (err) throw err;
    console.log(`> Ready on http://localhost:3000`);
  });
});