import json
import unittest

import httpx
from fastapi.testclient import TestClient

from chatbot.server import Config, create_app

EVENTS = ('data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
          'data: {"choices":[{"delta":{"content":"world"},"finish_reason":"stop"}]}\n\n'
          'data: [DONE]\n\n')
PAYLOAD = {"messages": [{"role": "user", "content": "Hi"}]}


class ChatTests(unittest.TestCase):
    def make_client(self, handler=None, **kwargs):
        if handler is None:
            handler = lambda req: httpx.Response(200, text=EVENTS, headers={"content-type": "text/event-stream"})
        config = Config(allowed_hosts=("testserver",), **kwargs)
        return TestClient(create_app(config, httpx.MockTransport(handler)))

    def test_stream_and_multi_turn(self):
        captured = []
        def handler(req):
            captured.append(json.loads(req.content))
            self.assertEqual(req.headers["authorization"], "Bearer secret")
            return httpx.Response(200, text=EVENTS, headers={"content-type": "text/event-stream"})
        with self.make_client(handler, api_key="secret", system_note="Use examples.") as client:
            payload = {"style": "analytical", "messages": [
                {"role": "user", "content": "Hello"},
                {"role": "assistant", "content": "Hi"},
                {"role": "user", "content": "Explain this."}
            ]}
            result = client.post("/api/chat", json=payload)
            self.assertEqual(result.status_code, 200)
            self.assertEqual([json.loads(x) for x in result.text.splitlines()],
                             [{"type":"delta","text":"Hello "},{"type":"delta","text":"world"},{"type":"done"}])
            self.assertEqual(captured[0]["messages"][1:], payload["messages"])
            self.assertIn("Use examples.", captured[0]["messages"][0]["content"])
            self.assertIn("tradeoffs", captured[0]["messages"][0]["content"])
            self.assertNotIn("secret", client.get("/api/config").text)

    def test_validation_and_security(self):
        with self.make_client() as client:
            self.assertEqual(client.post("/api/chat", json={"messages":[{"role":"system","content":"bad"}]}).status_code, 422)
            self.assertEqual(client.post("/api/chat", json={"messages":[{"role":"user","content":" "}]}).status_code, 422)
            self.assertEqual(client.post("/api/chat", json={"messages":[{"role":"user","content":"x"*12001}]}).status_code, 422)
            self.assertEqual(client.post("/api/chat", json=PAYLOAD, headers={"origin":"https://evil.example"}).status_code, 403)
            self.assertEqual(client.post("/api/chat", json=PAYLOAD, headers={"host":"evil.example"}).status_code, 400)
            self.assertEqual(client.post("/api/chat", content="hello").status_code, 415)
            self.assertEqual(client.post("/api/chat", content="x"*160001, headers={"content-type":"application/json"}).status_code, 413)
            self.assertIn("frame-ancestors 'none'", client.get("/").headers["content-security-policy"])
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/static/chat.js").status_code, 200)

    def test_provider_failure_and_recovery(self):
        with self.make_client(lambda req:httpx.Response(401,text="secret diagnostic")) as client:
            result = client.post("/api/chat",json=PAYLOAD)
            self.assertEqual(json.loads(result.text)["type"],"error")
            self.assertNotIn("secret diagnostic", result.text)
        def unavailable(req):
            raise httpx.ConnectError("unavailable")
        with self.make_client(unavailable) as client:
            self.assertEqual(json.loads(client.post("/api/chat",json=PAYLOAD).text)["type"],"error")

    def test_bad_stream(self):
        with self.make_client(lambda req:httpx.Response(200,text='data: invalid\n',headers={"content-type":"text/event-stream"})) as client:
            self.assertEqual(json.loads(client.post("/api/chat",json=PAYLOAD).text)["type"],"error")
        with self.make_client(lambda req:httpx.Response(200,text=EVENTS.split('data: [DONE]')[0].split('data: {"choices":[{"delta":{"content":"world"}')[0],headers={"content-type":"text/event-stream"})) as client:
            self.assertEqual(json.loads(client.post("/api/chat",json=PAYLOAD).text.splitlines()[-1])["type"],"error")

    def test_rate_limit(self):
        with self.make_client(requests_per_minute=1) as client:
            self.assertEqual(client.post("/api/chat",json=PAYLOAD).status_code,200)
            self.assertEqual(client.post("/api/chat",json=PAYLOAD).status_code,429)

    def test_remote_transport_security(self):
        with self.assertRaises(ValueError):
            Config(base_url="http://example.com/v1").validate()


if __name__ == "__main__":
    unittest.main()
