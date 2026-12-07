"""Serve CrazySim's local raw grayscale camera stream as /frame.jpg.

Run CrazySim's crazysim.py with --camera and use this relay as the UDP frame
receiver. The CPX bridge also binds that port, so choose one frame receiver.
"""

import argparse
import io
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class CameraFrames:
    """Keep a complete recent frame while rejecting incomplete UDP sequences."""

    def __init__(self):
        self.lock = threading.Lock()
        self.jpeg = b""
        self.received_at = 0.0

    def receive(self, sock):
        from PIL import Image

        chunks = []
        shape = None
        while True:
            packet, _ = sock.recvfrom(65535)
            if len(packet) < 8:
                continue
            seq, total, width, height = struct.unpack("<HHHH", packet[:8])
            if seq == 0:
                chunks = []
                shape = (total, width, height)
            # The simulator has no frame ID. Require contiguous chunks from a
            # loopback sender and restart assembly whenever a first chunk arrives.
            if shape != (total, width, height) or seq != len(chunks):
                chunks = []
                shape = None
                continue
            if not (0 < total <= 128 and 0 < width * height <= 4194304):
                continue
            chunks.append(packet[8:])
            if len(chunks) == total:
                pixels = b"".join(chunks)
                if len(pixels) == width * height:
                    buffer = io.BytesIO()
                    Image.frombytes("L", (width, height), pixels).save(buffer, format="JPEG")
                    with self.lock:
                        self.jpeg = buffer.getvalue()
                        self.received_at = time.monotonic()
                chunks = []
                shape = None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frame-port", type=int, default=5200)
    parser.add_argument("--http-port", type=int, default=8090)
    args = parser.parse_args()
    frames = CameraFrames()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", args.frame_port))
    threading.Thread(target=frames.receive, args=(sock,), daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/frame.jpg":
                self.send_error(404)
                return
            with frames.lock:
                jpeg, age = frames.jpeg, time.monotonic() - frames.received_at
            if not jpeg or age > 2.0:
                self.send_error(503, "Waiting for a fresh simulator camera frame")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(jpeg)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(jpeg)

    server = ThreadingHTTPServer(("127.0.0.1", args.http_port), Handler)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        sock.close()


if __name__ == "__main__":
    main()
