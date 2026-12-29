"""Images must get through Streamlit's web server middleware.

Page tests run without the web server, so they missed a Starlette update that made
every image under /media/ (the browser tab icon, for one) answer with a 500 error.
"""

import pytest
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Route
from starlette.testclient import TestClient
from streamlit.web.server.starlette.starlette_app import create_streamlit_middleware

IMAGE = b"\x89PNG\r\n\x1a\n" + b"0" * 2000


@pytest.mark.parametrize("encoding", ["gzip", "identity"])
def test_images_are_served_through_the_streamlit_middleware(encoding):
    app = Starlette(
        routes=[Route("/media/logo.png", lambda _: Response(IMAGE, media_type="image/png"))],
        middleware=create_streamlit_middleware(),
    )

    response = TestClient(app).get("/media/logo.png", headers={"Accept-Encoding": encoding})

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == IMAGE
