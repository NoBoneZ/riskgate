"""Fake partner endpoint for the compose demo. Prints webhooks, doesn't verify them
(the secret is per key; README shows how to verify)."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        print(
            f"{body['type']} event={body['id']} transaction={body['data']['id']} "
            f"decision={body['data']['decision']} basis={body['data']['decision_basis']} "
            f"signature={self.headers['Vantrace-Signature']}",
            flush=True,
        )
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Receiver).serve_forever()
