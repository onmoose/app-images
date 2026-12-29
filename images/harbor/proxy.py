"""A small reverse proxy in front of `harbor view`. Python and the libraries Harbor already installs.

`harbor view --server` refuses to bind beyond loopback on purpose: it holds the
server key and shows job configs. It also admits a write only from a loopback
address, and only when the browser's Origin names a loopback Host. Behind moose's
address those checks would refuse every click that changes something.

So start.sh runs the viewer on 127.0.0.1:8391, and this proxy listens on port
8080. It sets Host to the viewer's own address, and Origin to match when the
browser sent one, so the viewer sees an ordinary local request. moose already
puts the app behind the box login, so the proxy adds no login of its own, and the
job server's own port (8390) is never reachable from outside the container.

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

client = httpx.AsyncClient(base_url=ORIGIN, timeout=None, follow_redirects=False)


async def forward(request: Request) -> Response:
    headers = [(k, v) for k, v in request.headers.items() if k.lower() not in HOP and k.lower() not in ("host", "origin")]
    headers.append(("host", VIEWER))
    if "origin" in request.headers:
        headers.append(("origin", ORIGIN))
    upstream = client.build_request(
        request.method, request.url.path, params=request.query_params.multi_items(),
        headers=headers, content=request.stream(),
    )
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
