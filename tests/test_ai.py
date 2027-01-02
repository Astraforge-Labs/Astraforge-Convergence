# SPDX-License-Identifier: AGPL-3.0-only
import base64
import hashlib
import json
import random
import time
import unittest
from urllib.parse import parse_qs, urlsplit

from astraforge import chatgpt, context, providers
from astraforge.errors import AppError, ServiceError
from tests.support import AppCase, openai_reply, sse

LONG = "The access review covers forty applications and each owner confirms who still needs access. "


class ContextTests(unittest.TestCase):
    def test_normal_answer_stays_in_the_next_request(self):
        history = [{"role": "user", "content": "Write the plan"}, {"role": "assistant", "content": (LONG * 60)[:3600]}]
        plan = context.plan(history, "Make that shorter", 4096, 1024)
        self.assertEqual([m["role"] for m in plan.messages], ["user", "assistant", "user"])
        self.assertEqual((plan.omitted, plan.shortened), (0, False))

    def test_very_long_answer_is_shortened_but_keeps_its_ending(self):
        history = [{"role": "user", "content": "Go"}, {"role": "assistant", "content": LONG * 300 + "THE LAST WORDS"}]
        plan = context.plan(history, "Continue", 4096, 1024)
        self.assertTrue(plan.shortened)
        self.assertIn("THE LAST WORDS", "".join(m["content"] for m in plan.messages))
        self.assertEqual(plan.messages[0]["role"], "user")

    def test_never_over_the_limit(self):
        for text in (LONG, "यह एक परीक्षण वाक्य है। ", "def f(x):\n    return {x: [1, 2]}\n", "🙂🚀 "):
            history = [{"role": r, "content": text * n} for n in range(1, 60) for r in ("user", "assistant")]
            plan = context.plan(history, text * 20, 4096, 1024)
            total = sum(context.estimate(m["content"]) for m in plan.messages) + context.estimate(context.SYSTEM)
            self.assertLessEqual(total, 4096 - 1024)
            self.assertGreater(plan.omitted, 0)

    def test_oversized_message_is_refused_with_numbers(self):
        with self.assertRaisesRegex(AppError, "tokens"):
            context.plan([], "x" * 100000, 4096, 1024)

    def test_calibration_moves_slowly_and_stays_bounded(self):
        self.assertAlmostEqual(context.calibrate(1.0, 1000, 1000), 1.015)
        self.assertLessEqual(context.calibrate(1.0, 1000, 10**9), 3.0)
        self.assertEqual(context.calibrate(1.0, 1000, None), 1.0)


class ProviderTests(AppCase):
    def run_model(self, provider, body, **extra):
        fake = self.online(lambda r: (200, body))
        model = self.app.models.get(self.add_model(provider, **extra))
        events = list(
            providers.stream(model, self.app.models.key(model), "SYSTEM", [{"role": "user", "content": "Hi"}])
        )
        return fake.requests[-1], "".join(e.get("text", "") for e in events), events[-1]

    def test_openai(self):
        request, text, end = self.run_model("openai", openai_reply("Hello"))
        self.assertEqual((request["host"], request["path"]), ("api.openai.com", "/v1/chat/completions"))
        self.assertEqual(request["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(request["json"]["max_completion_tokens"], 1024)
        self.assertNotIn("temperature", request["json"])
        self.assertEqual((text, end["done"]), ("Hello", "complete"))

    def test_anthropic(self):
        body = sse(
            {"type": "message_start", "message": {"usage": {"input_tokens": 9}}},
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hello"}},
            {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}},
            {"type": "message_stop"},
        )
        request, text, end = self.run_model("anthropic", body)
        self.assertEqual(
            (request["path"], request["headers"]["x-api-key"], request["json"]["system"]),
            ("/v1/messages", "test-key", "SYSTEM"),
        )
        self.assertIn("anthropic-version", {k.lower() for k in request["headers"]})
        self.assertEqual((text, end), ("Hello", {"done": "length", "input": 9}))

    def test_gemini(self):
        body = sse(
            {
                "candidates": [{"content": {"parts": [{"text": "Hello"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 7},
            }
        )
        request, text, end = self.run_model("gemini", body, model="gemini-test")
        self.assertEqual(request["path"], "/v1beta/models/gemini-test:streamGenerateContent?alt=sse")
        self.assertNotIn("test-key", request["path"])
        self.assertEqual((text, end), ("Hello", {"done": "complete", "input": 7}))

    def test_ollama(self):
        body = b'{"message":{"content":"Hello"},"done":false}\n{"message":{"content":""},"done":true,"done_reason":"length","prompt_eval_count":5}\n'
        request, text, end = self.run_model("ollama", body, key="")
        self.assertEqual((request["path"], request["json"]["options"]["num_ctx"]), ("/api/chat", 4096))
        self.assertEqual((text, end["done"]), ("Hello", "length"))

    def test_native_provider_calls_and_result_formats(self):
        instruction = 'DO {"do":"list.add","text":"Review"}'
        args = json.dumps({"instruction": instruction})
        samples = {
            "openai": sse(
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "c1",
                                        "function": {"name": "astraforge_instruction", "arguments": args[:10]},
                                    }
                                ]
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "delta": {"tool_calls": [{"index": 0, "function": {"arguments": args[10:]}}]},
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
            ),
            "chatgpt": sse(
                {
                    "type": "response.output_item.done",
                    "output_index": 0,
                    "item": {
                        "type": "function_call",
                        "call_id": "c1",
                        "name": "astraforge_instruction",
                        "arguments": args,
                    },
                },
                {
                    "type": "response.completed",
                    "response": {
                        "output": [
                            {
                                "type": "function_call",
                                "call_id": "c1",
                                "name": "astraforge_instruction",
                                "arguments": args,
                            }
                        ]
                    },
                },
            ),
            "anthropic": sse(
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "tool_use", "id": "c1", "name": "astraforge_instruction", "input": {}},
                },
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "input_json_delta", "partial_json": args},
                },
                {"type": "message_delta", "delta": {"stop_reason": "tool_use"}},
                {"type": "message_stop"},
            ),
            "gemini": sse(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "id": "c1",
                                            "name": "astraforge_instruction",
                                            "args": {"instruction": instruction},
                                        },
                                        "thoughtSignature": "opaque",
                                    }
                                ]
                            },
                            "finishReason": "STOP",
                        }
                    ]
                }
            ),
        }
        for provider, body in samples.items():
            with self.subTest(provider=provider):
                fake = self.online(lambda r: (200, body))
                model = {
                    "provider": provider,
                    "base_url": providers.BY_ID[provider]["base"],
                    "model": "test",
                    "max_output": 1024,
                    "context": 8192,
                }
                events = list(
                    providers.stream(
                        model, "test-key", "SYSTEM", [{"role": "user", "content": "Create a to-do"}], native=True
                    )
                )
                call = next(e["native_calls"][0] for e in events if e.get("native_calls"))
                self.assertEqual(json.loads(call["instruction"][3:]), {"do": "list.add", "text": "Review"})
                self.assertIn("tools", fake.requests[-1]["json"])
                _, _, next_body = providers._build(
                    model,
                    "test-key",
                    "SYSTEM",
                    [
                        {"role": "assistant", "content": instruction, "native_calls": [call]},
                        {"role": "user", "content": "Recorded success", "native_results": [call]},
                    ],
                    True,
                )
                raw = json.dumps(next_body)
                self.assertIn("Recorded success", raw)
                self.assertIn("c1", raw)
                if provider == "gemini":
                    self.assertIn("opaque", raw)
                fake.__exit__()

    def test_native_tool_rejection_falls_back_to_text_before_work(self):
        calls = []

        def respond(request):
            calls.append(request)
            return (
                (400, {"error": {"message": "tools unsupported"}}) if len(calls) == 1 else (200, openai_reply("Hello"))
            )

        self.online(respond)
        model = self.app.models.get(self.add_model("openai"))
        events = list(providers.stream(model, "test-key", "SYSTEM", [{"role": "user", "content": "Hi"}], native=True))
        self.assertEqual("".join(e.get("text", "") for e in events), "Hello")
        self.assertIn("tools", calls[0]["json"])
        self.assertNotIn("tools", calls[1]["json"])

    def test_native_incomplete_and_wrong_tool_are_not_emitted(self):
        model = {
            "provider": "openai",
            "base_url": providers.BY_ID["openai"]["base"],
            "model": "test",
            "max_output": 1024,
            "context": 8192,
        }
        args = json.dumps({"instruction": 'DO {"do":"list.add","text":"Review"}'})
        for finish, name in (("length", "astraforge_instruction"), ("tool_calls", "unexpected")):
            fake = self.online(
                lambda r: (
                    200,
                    sse(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {"index": 0, "id": "c1", "function": {"name": name, "arguments": args}}
                                        ]
                                    },
                                    "finish_reason": finish,
                                }
                            ]
                        }
                    ),
                )
            )
            if finish == "length":
                events = list(providers.stream(model, "test-key", "SYSTEM", [], native=True))
                self.assertFalse(any(e.get("native_calls") for e in events))
                self.assertEqual(events[-1]["done"], "length")
            else:
                with self.assertRaisesRegex(ServiceError, "invalid tool call"):
                    list(providers.stream(model, "test-key", "SYSTEM", [], native=True))
            fake.__exit__()

    def test_a_call_with_several_lines_is_read(self):
        """Some models put more than one line into one call. An answer was lost by that."""
        one, two = 'LOOK {"what": "tickets"}', 'LOOK {"what": "releases", "text": "a } b"}'
        line = lambda text: providers._call_line(json.dumps({"instruction": text}))
        self.assertEqual(line(one), one)
        self.assertEqual(line(f"{one}\n{two}"), f"{one}\n{two}")
        for wrong in ("", "hello", f"{one} and then", f"{one}\nRUN {{}}", 'DO {"do": ', "DO [1]"):
            self.assertIsNone(line(wrong), wrong)

    def test_a_refusal_and_many_calls_are_answers_too(self):
        model = {"model": "test", "max_output": 1024, "context": 32000}
        model |= {"provider": "chatgpt", "base_url": providers.BY_ID["chatgpt"]["base"]}
        end = {"type": "response.completed", "response": {"usage": {"input_tokens": 5}}}
        self.online(lambda r: (200, sse({"type": "response.refusal.delta", "delta": "I cannot help with that."}, end)))
        events = list(providers.stream(model, "test-key", "SYSTEM", []))
        self.assertEqual("".join(e.get("text", "") for e in events), "I cannot help with that.")
        model |= {"provider": "openai", "base_url": providers.BY_ID["openai"]["base"]}
        args = json.dumps({"instruction": 'DO {"do":"list.add","text":"Review"}'})
        call = lambda n: {"index": n, "id": f"c{n}", "function": {"name": "astraforge_instruction", "arguments": args}}
        delta = {"delta": {"tool_calls": [call(n) for n in range(8)]}, "finish_reason": "tool_calls"}
        self.online(lambda r: (200, sse({"choices": [delta]})))
        events = list(providers.stream(model, "test-key", "SYSTEM", [], native=True))
        self.assertEqual([len(e["native_calls"]) for e in events if "native_calls" in e], [6])

    def test_stream_that_stops_early_is_an_error(self):
        with self.assertRaisesRegex(ServiceError, "before finishing"):
            self.run_model("openai", sse({"choices": [{"delta": {"content": "Hel"}}]}))

    def test_provider_errors_are_clear_and_never_echo_the_key(self):
        for status, body, words in (
            (401, {"error": "bad test-key"}, "did not accept the key"),
            (429, {"error": {"code": "insufficient_quota"}}, "no credit"),
            (400, {"error": "maximum context length"}, "too long"),
            (400, {"error": "temperature unsupported"}, "temperature"),
        ):
            fake = self.online(lambda r: (status, body))
            model = self.app.models.get(self.add_model("openai"))
            with self.assertRaisesRegex(ServiceError, words) as caught:
                list(providers.stream(model, "test-key", "", []))
            self.assertNotIn("test-key", str(caught.exception))
            fake.__exit__()

    def test_provider_usage_limit_reset_is_real_or_unknown(self):
        from astraforge import net
        from astraforge.errors import UsageLimit

        self.assertEqual(net.retry_at("120", 1000), 1120)
        self.assertIsNone(net.retry_at("not a date", 1000))
        error = providers._failure(429, b'{"error":{"code":"usage_limit"}}', "example.test", plan=True)
        self.assertIsInstance(error, UsageLimit)
        self.assertIsNone(error.reset_at)
        error = providers._failure(
            429, b'{"error":{"code":"usage_limit","resets_in_seconds":60}}', "example.test", plan=True
        )
        self.assertGreater(error.reset_at, 0)

    def test_cut_off_answer_is_never_used_for_changes(self):
        self.online(lambda r: (200, openai_reply("half a file", "length")))
        with self.assertRaisesRegex(ServiceError, "cut off"):
            self.app.models.ask(self.add_model(), "system", "prompt", "test")

    def test_find_models(self):
        self.online(lambda r: (200, {"data": [{"id": "a", "context_length": 32000}, {"id": "b"}]}))
        found = self.app.models.discover({"provider": "openrouter", "key": "k"})
        self.assertEqual([(m["id"], m["context"]) for m in found], [("a", 32000), ("b", 0)])

    def test_fixed_providers_cannot_be_pointed_elsewhere(self):
        with self.assertRaises(AppError):
            self.app.models.add({"provider": "openai", "base_url": "https://evil.example", "key": "k", "model": "m"})
        with self.assertRaises(AppError):
            self.app.models.add(
                {"provider": "azure-openai", "base_url": "https://evil.example/v1", "key": "k", "model": "m"}
            )

    def test_key_is_kept_out_of_lists_and_reused_only_for_the_same_service(self):
        first = self.add_model("openai", key="secret-one")
        self.assertNotIn("secret-one", json.dumps(self.app.models.list()))
        again = self.app.models.get(self.add_model("openai", key="", same_key_as=first))
        self.assertEqual(self.app.models.key(again), "secret-one")
        with self.assertRaisesRegex(AppError, "API key"):
            self.add_model("mistral", key="", same_key_as=first)

    def test_impossible_limits_are_refused(self):
        with self.assertRaises(AppError):
            self.add_model(context=4096, max_output=4096)


class ChatTests(AppCase):
    def test_conversation_is_saved_and_sent_back(self):
        fake = self.online(lambda r: (200, openai_reply("Answer one")))
        model = self.add_model()
        chat = self.app.chat.create(model)["id"]
        events = list(self.app.chat.send(chat, model, "Question one"))
        self.assertEqual([e["type"] for e in events], ["start", "text", "done"])
        list(self.app.chat.send(chat, model, "Question two"))
        sent = [m["content"] for m in fake.requests[-1]["json"]["messages"]]
        self.assertEqual(sent[1:], ["Question one", "Answer one", "Question two"])
        saved = self.app.chat.get(chat)
        self.assertEqual((saved["title"], len(saved["messages"])), ("Question one", 4))

    def test_nothing_is_saved_when_the_provider_refuses(self):
        self.online(lambda r: (401, {}))
        model = self.add_model()
        chat = self.app.chat.create(model)["id"]
        with self.assertRaises(ServiceError):
            list(self.app.chat.send(chat, model, "Hello"))
        self.assertEqual(self.app.chat.get(chat)["messages"], [])
        self.assertFalse(self.app.chat.busy)

    def test_stopping_keeps_the_part_that_arrived(self):
        self.online(
            lambda r: (
                200,
                sse(
                    {"choices": [{"delta": {"content": "Part"}}]},
                    {"choices": [{"delta": {"content": " two"}, "finish_reason": "stop"}]},
                ),
            )
        )
        model = self.add_model()
        chat = self.app.chat.create(model)["id"]
        stream = self.app.chat.send(chat, model, "Hello")
        next(stream), next(stream)
        stream.close()
        last = self.app.chat.get(chat)["messages"][-1]
        self.assertEqual((last["content"], last["finish"]), ("Part", "stopped"))
        self.assertFalse(self.app.chat.busy)


def _prime(bits):
    while True:
        n = random.getrandbits(bits) | (3 << (bits - 2)) | 1
        if any(n % p == 0 for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)) or n % 65537 == 1:
            continue
        d, s = n - 1, 0
        while d % 2 == 0:
            d, s = d // 2, s + 1
        for _ in range(8):
            x = pow(random.randrange(2, n - 1), d, n)
            if x in (1, n - 1):
                continue
            for _ in range(s - 1):
                x = x * x % n
                if x == n - 1:
                    break
            else:
                break
        else:
            return n


class ChatGPTTests(AppCase):
    @classmethod
    def setUpClass(cls):
        p, q = _prime(1024), _prime(1024)
        cls.n, cls.d = p * q, pow(65537, -1, (p - 1) * (q - 1))
        b64 = lambda i: base64.urlsafe_b64encode(i.to_bytes((i.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()
        cls.jwk = {"kid": "k1", "kty": "RSA", "n": b64(cls.n), "e": b64(65537)}

    def token(self, **claims):
        part = lambda v: base64.urlsafe_b64encode(json.dumps(v).encode()).rstrip(b"=").decode()
        text = part({"alg": "RS256", "kid": "k1"}) + "." + part(claims)
        size = (self.n.bit_length() + 7) // 8
        digest = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(text.encode()).digest()
        block = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
        signed = pow(int.from_bytes(block, "big"), self.d, self.n).to_bytes(size, "big")
        return text + "." + base64.urlsafe_b64encode(signed).rstrip(b"=").decode()

    def flow(self, scope=chatgpt.SCOPES, change=None):
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.app.chatgpt.start(7320)).query).items()}
        claims = {
            "iss": chatgpt.ISSUER,
            "aud": "oaiapp_1",
            "nonce": query["nonce"],
            "exp": time.time() + 600,
            "sub": "u",
            **(change or {}),
        }

        def reply(r):
            if r["path"].endswith("openid-configuration"):
                return 200, {"jwks_uri": chatgpt.ISSUER + "/jwks", "revocation_endpoint": chatgpt.ISSUER + "/revoke"}
            if r["path"] == "/jwks":
                return 200, {"keys": [self.jwk]}
            if r["path"] == "/revoke":
                return 200, b""
            return 200, {
                "id_token": self.token(**claims),
                "access_token": "access-" + str(len(fake.requests)),
                "refresh_token": "refresh",
                "expires_in": 1,
                "scope": scope,
            }

        fake = self.online(reply)
        return query, fake

    def test_full_sign_in_refresh_and_sign_out(self):
        query, fake = self.flow()
        self.assertEqual(
            (query["client_id"], query["agent_name_hint"], query["redirect_uri"]),
            ("dynamic_agent_client", "AstraForge", "http://127.0.0.1:7320/auth/callback"),
        )
        self.app.chatgpt.finish({"state": query["state"], "code": "c", "client_id": "oaiapp_1"})
        form = parse_qs(fake.requests[0]["raw"].decode())
        self.assertEqual(form["client_id"], ["oaiapp_1"])
        self.assertEqual(
            base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"][0].encode()).digest()).rstrip(b"=").decode(),
            query["code_challenge"],
        )
        self.assertTrue(self.app.chatgpt.connected())
        self.app.chatgpt.token()  # expired after one second, so this refreshes
        self.assertEqual(parse_qs(fake.requests[-1]["raw"].decode())["grant_type"], ["refresh_token"])
        self.app.chatgpt.sign_out()
        self.assertFalse(self.app.chatgpt.connected())
        self.assertIn("client_id=oaiapp_1", self.app.chatgpt.start(7320))

    def test_bad_replies_are_refused(self):
        for change, scope in (
            ({"nonce": "other"}, chatgpt.SCOPES),
            ({"aud": "someone"}, chatgpt.SCOPES),
            ({"exp": 1}, chatgpt.SCOPES),
            ({"iss": "https://evil"}, chatgpt.SCOPES),
            ({}, "openid"),
        ):
            query, fake = self.flow(scope, change)
            with self.assertRaises(AppError):
                self.app.chatgpt.finish({"state": query["state"], "code": "c", "client_id": "oaiapp_1"})
            self.assertFalse(self.app.chatgpt.connected())
            fake.__exit__()

    def test_state_works_once(self):
        query, _ = self.flow()
        with self.assertRaises(AppError):
            self.app.chatgpt.finish({"state": "guess", "code": "c"})
        self.app.chatgpt.finish({"state": query["state"], "code": "c", "client_id": "oaiapp_1"})
        with self.assertRaises(AppError):
            self.app.chatgpt.finish({"state": query["state"], "code": "c", "client_id": "oaiapp_1"})

    def test_changed_signature_is_refused(self):
        token = self.token(sub="u")
        head, body, signature = token.split(".")
        other = base64.urlsafe_b64encode(b'{"sub":"admin"}').rstrip(b"=").decode()
        with self.assertRaises(AppError):
            chatgpt.verify_rs256(f"{head}.{other}.{signature}", [self.jwk])
        self.assertEqual(chatgpt.verify_rs256(token, [self.jwk])["sub"], "u")
