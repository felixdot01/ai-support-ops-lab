from hefstai_agent.chatwoot import default_headers


def test_loopback_http_marks_request_as_https():
    h = default_headers("http://127.0.0.1:3000", "tok")
    assert h == {"api_access_token": "tok", "X-Forwarded-Proto": "https"}


def test_public_or_https_urls_get_no_forwarded_header():
    assert "X-Forwarded-Proto" not in default_headers("https://support.example.com", "tok")
    assert "X-Forwarded-Proto" not in default_headers("http://chatwoot.example.com", "tok")
