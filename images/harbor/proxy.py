"""A small reverse proxy in front of `harbor view`. Python and the libraries Harbor already installs.

start.sh runs `harbor view /data/jobs --jobs` (folder mode) on 127.0.0.1:8391. The viewer
binds to loopback on purpose, and it admits a write only when the browser's Origin names a
loopback Host. Behind moose's address that check would refuse every click that changes
something, such as New Job.

This proxy listens on port 8080, the one port moose routes. It sets Host to the viewer's own
address. It also sets Origin to match, but only when the browser's Origin is this app's own
(same host and port as the Host header the browser sent, scheme ignored, because the box
ingress ends TLS). Any other Origin goes through unchanged, so the viewer's own cross-site
write check still turns away a page on another site. A request with no Origin stays without
one. It drops the headers an ingress adds to name the client (X-Forwarded-For and the rest),
so the viewer sees the proxy's own loopback address.

moose already puts the app behind the box login, so the proxy adds no login of its own. In
folder mode every request reaches the viewer as local, so a write with no Origin (a
non-browser client) is also accepted. There is no job server and no other port: only 8080 is
reachable from outside the container.

Responses stream as they arrive, so an open event stream keeps working.
"""

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route

VIEWER = "127.0.0.1:8391"
ORIGIN = "http://" + VIEWER

# Headers of one connection, not of the request (RFC 9110 7.6.1).
HOP = {"connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade", "te", "trailer",
       "proxy-authorization", "proxy-authenticate"}

# Headers an ingress adds to say where a request really came from. The viewer's uvicorn trusts
# them from a loopback peer, so a forwarded client address would make the viewer treat every
# request as remote and refuse it ("Server-mode viewer requires local access"). The proxy
# drops them: the viewer must see the proxy's own loopback address. moose's Caddy sets
# X-Forwarded-For, X-Forwarded-Host, X-Forwarded-Proto and Via.
FORWARDED = {"x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-forwarded-port", "x-forwarded-prefix",
             "x-real-ip", "forwarded", "via"}

client = httpx.AsyncClient(base_url=ORIGIN, timeout=None, follow_redirects=False)


def upstream_origin(origin, host):
    """The Origin to send to the viewer, or None for no Origin.

    The app's own origin becomes the loopback one the viewer admits. The match is on
    host and port only: the browser says https and this request arrived as http.
    Anything else, including "null", is passed on as it is, and the viewer rejects it.
    """
    if origin is None:
        return None
    own = origin.split("://", 1)[-1].rstrip("/").lower() if "://" in origin else None
    if own is not None and host and own == host.strip().lower():
        return ORIGIN
    return origin


async def forward(request: Request) -> Response:
    headers = [(k, v) for k, v in request.headers.items() if k.lower() not in HOP and k.lower() not in FORWARDED and k.lower() not in ("host", "origin")]
    headers.append(("host", VIEWER))
    origin = upstream_origin(request.headers.get("origin"), request.headers.get("host"))
    if origin is not None:
        headers.append(("origin", origin))
    # The raw path and query, so a trial file name with %, ? or # is not parsed again.
    path = request.scope.get("raw_path") or request.url.path.encode()
    query = request.scope.get("query_string", b"")
    target = ORIGIN + path.decode("latin-1") + ("?" + query.decode("latin-1") if query else "")
    upstream = client.build_request(request.method, httpx.URL(target), headers=headers, content=request.stream())
    try:
        reply = await client.send(upstream, stream=True)
    except httpx.HTTPError:
        return Response("The viewer is not answering\n", status_code=502, media_type="text/plain")
    out = [(k, v) for k, v in reply.headers.multi_items() if k.lower() not in HOP]
    # A redirect that names the viewer's own address must stay on the address the browser used.
    out = [(k, v[len(ORIGIN):] or "/" if k.lower() == "location" and v.startswith(ORIGIN) else v) for k, v in out]
    response = StreamingResponse(reply.aiter_raw(), status_code=reply.status_code, background=BackgroundTask(reply.aclose))
    # Set the raw list, so a repeated header (Set-Cookie) keeps every value.
    response.raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in out]
    return response


app = Starlette(routes=[Route("/{path:path}", forward, methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])])

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080, log_level="warning", proxy_headers=False)
