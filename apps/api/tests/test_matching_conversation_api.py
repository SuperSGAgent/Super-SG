def test_matching_route_is_registered():
    from api.main import app
    assert "/api/v1/rentals/conversation" in app.openapi()["paths"]
