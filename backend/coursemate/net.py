"""Shared HTTPS settings for outgoing requests (pasted webpages, Google Drive)."""
import ssl

try:                            # Mozilla's CA bundle: Windows Python often can't verify
    import certifi              # chains browsers accept ("unable to get local issuer")
    SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CONTEXT = ssl.create_default_context()
