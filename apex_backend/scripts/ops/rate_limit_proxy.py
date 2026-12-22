"""
Rate Limit Proxy Server
======================

This proxy server sits between your application and the LLM API endpoint
to enforce rate limiting without requiring any code changes to the existing
application.

Features:
- Configurable request rate limiting
- Automatic retry with exponential backoff
- Request queuing to prevent overwhelming the API
- No code changes required to existing application
- Environment configurable

Usage:
    python rate_limit_proxy.py

Configuration:
    All settings can be configured via environment variables in llm.env
"""

import os
import time
import json
import threading
import queue
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse
import requests

# Load configuration from environment
class RateLimitProxyConfig:
    def __init__(self):
        # Rate limiting
        self.MAX_REQUESTS_PER_MINUTE = int(os.environ.get('RATE_LIMIT_MAX_REQUESTS', '30'))
        self.REQUEST_WINDOW_SECONDS = int(os.environ.get('RATE_LIMIT_WINDOW_SECONDS', '60'))
        self.MAX_CONCURRENT_REQUESTS = int(os.environ.get('MAX_CONCURRENT_REQUESTS', '2'))

        # Retry configuration
        self.MAX_RETRIES = int(os.environ.get('MAX_RETRIES', '3'))
        self.RETRY_DELAY = float(os.environ.get('RETRY_DELAY', '5.0'))
        self.RETRY_DELAY_429 = float(os.environ.get('RETRY_DELAY_429', '20.0'))

        # Target API
        self.TARGET_API_URL = os.environ.get('LLM_API_URL', 'http://devapexllm.nse.co.in:8080/apex-coder-max/v1/chat/completions')
        self.TARGET_API_KEY = os.environ.get('LLM_API_KEY', 'token-apex9821')

        # Server
        self.PROXY_PORT = int(os.environ.get('PROXY_PORT', '8081'))
        self.PROXY_HOST = os.environ.get('PROXY_HOST', '0.0.0.0')

        # Logging
        self.LOG_REQUESTS = os.environ.get('LOG_REQUESTS', '1') == '1'

# Configuration instance
config = RateLimitProxyConfig()

# Rate limiting state
class RateLimiter:
    def __init__(self):
        self.request_times = queue.Queue(maxsize=config.MAX_REQUESTS_PER_MINUTE)
        self.lock = threading.Lock()
        self.semaphore = threading.Semaphore(config.MAX_CONCURRENT_REQUESTS)

    def wait_for_token(self):
        """Wait until a request slot is available"""
        self.semaphore.acquire()
        return self.semaphore

    def release_token(self):
        """Release a request slot"""
        self.semaphore.release()

    def is_rate_limited(self):
        """Check if we've exceeded the rate limit"""
        with self.lock:
            current_time = time.time()
            # Remove old requests
            while not self.request_times.empty():
                oldest_time = self.request_times.queue[0]
                if current_time - oldest_time > config.REQUEST_WINDOW_SECONDS:
                    self.request_times.get()
                else:
                    break
            # Check if we can make another request
            return self.request_times.qsize() >= config.MAX_REQUESTS_PER_MINUTE

    def record_request(self):
        """Record a request for rate limiting"""
        with self.lock:
            self.request_times.put(time.time())

rate_limiter = RateLimiter()

# Request queue for sequential processing
request_queue = queue.Queue()
processing = False
queue_lock = threading.Lock()

def process_request_in_background():
    """Process requests from the queue in the background"""
    global processing
    while True:
        try:
            request_data = request_queue.get()
            if request_data is None:  # Sentinel value to stop
                break

            method, path, headers, body = request_data
            process_request(method, path, headers, body)
        except Exception as e:
            print(f"Error processing request: {e}")
        finally:
            request_queue.task_done()

# Start background processor
threading.Thread(target=process_request_in_background, daemon=True).start()

def process_request(method, path, headers, body):
    """Process a single request with rate limiting and retries"""
    token = rate_limiter.wait_for_token()

    try:
        # Wait for rate limit slot
        while rate_limiter.is_rate_limited():
            oldest_time = rate_limiter.request_times.queue[0] if not rate_limiter.request_times.empty() else 0
            wait_time = max(0, config.REQUEST_WINDOW_SECONDS - (time.time() - oldest_time) + 1)
            if config.LOG_REQUESTS:
                print(f"Rate limited, waiting {wait_time:.1f} seconds")
            time.sleep(wait_time)

        # Record the request
        rate_limiter.record_request()

        # Forward to target API with retries
        for attempt in range(config.MAX_RETRIES):
            try:
                if config.LOG_REQUESTS:
                    print(f"Attempt {attempt + 1}/{config.MAX_RETRIES} to {config.TARGET_API_URL}")

                response = requests.post(
                    config.TARGET_API_URL,
                    headers={
                        'Content-Type': 'application/json',
                        'Authorization': f'Bearer {config.TARGET_API_KEY}',
                        'User-Agent': headers.get('User-Agent', 'RateLimitProxy/1.0')
                    },
                    data=body,
                    timeout=(15, 300)
                )

                # If successful, return the response
                if response.status_code == 200:
                    return response.status_code, response.headers, response.content

                # Handle rate limiting from target API
                if response.status_code == 429:
                    retry_after = response.headers.get('Retry-After', config.RETRY_DELAY_429)
                    try:
                        retry_after = float(retry_after)
                    except ValueError:
                        retry_after = config.RETRY_DELAY_429

                    wait_time = min(retry_after, config.RETRY_DELAY_429 * (2 ** attempt))
                    if config.LOG_REQUESTS:
                        print(f"Got 429, waiting {wait_time:.1f} seconds")
                    time.sleep(wait_time)
                    continue

                # For other errors, return immediately
                return response.status_code, response.headers, response.content

            except requests.exceptions.RequestException as e:
                if attempt < config.MAX_RETRIES - 1:
                    if config.LOG_REQUESTS:
                        print(f"Request failed: {e}, retrying in {config.RETRY_DELAY} seconds")
                    time.sleep(config.RETRY_DELAY)
                else:
                    return 500, {}, json.dumps({"error": f"Request failed after {config.MAX_RETRIES} attempts: {str(e)}"}).encode()

    except Exception as e:
        return 500, {}, json.dumps({"error": f"Proxy error: {str(e)}"}).encode()
    finally:
        rate_limiter.release_token()

class ProxyHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        """Handle POST requests"""
        global processing

        # Parse the request
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length) if content_length > 0 else b''

        # Add to queue for processing
        request_queue.put((self.command, self.path, dict(self.headers), body))

        # Send immediate response to client
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(json.dumps({"status": "queued", "message": "Request queued for processing"}).encode())

    def log_message(self, format, *args):
        """Disable default logging"""
        if config.LOG_REQUESTS:
            print(f"{self.address_string()} - {format % args}")

def run_proxy():
    """Run the proxy server"""
    print(f"Starting rate limit proxy on {config.PROXY_HOST}:{config.PROXY_PORT}")
    print(f"Target API: {config.TARGET_API_URL}")
    print(f"Rate limit: {config.MAX_REQUESTS_PER_MINUTE} requests per {config.REQUEST_WINDOW_SECONDS} seconds")
    print(f"Max concurrent: {config.MAX_CONCURRENT_REQUESTS}")
    print(f"Max retries: {config.MAX_RETRIES}")

    server = HTTPServer((config.PROXY_HOST, config.PROXY_PORT), ProxyHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down proxy server...")
    finally:
        server.server_close()

if __name__ == '__main__':
    run_proxy()