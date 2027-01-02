# SPDX-License-Identifier: AGPL-3.0-only
"""Finding what was said, folders for conversations, asking a question again, and giving a copy to the team."""

import json
import unittest

from astraforge import access
from astraforge.errors import AppError, NotFound
from tests.support import AppCase, openai_reply


class TalkCase(AppCase):
    def setUp(self):
        super().setUp()
        self.answers = []
        self.fake = self.online(lambda r: (200, openai_reply(self.answers.pop(0) if self.answers else "Fine."), {}))
        self.model = self.add_model(context=32_000, max_output=2000)

    def ask(self, method, path, body=None):
        return self.app.request(method, path, body or {})

    def talk(self, *questions, folder=None, **more):
        chat = self.app.chat.create(self.model, folder)["id"]
        for q in questions:
            self.say(chat, q, **more)
        return chat

    def say(self, chat, text, *answers, **more):
        self.answers = list(answers)
        list(self.app.chat.send(chat, self.model, text, **more))
        return self.fake.requests[-1]["json"]["messages"]


class SearchTests(TalkCase):
    def test_words_in_a_title_and_in_what_was_said(self):
        a, b = (
            self.talk("Plan the garden"),
            self.talk("Hello", "The rent of the flat is 900 euros and it goes up in May. " * 5),
        )
        self.app.chat.rename(a, "Garden 100%")
        find = lambda text: [(c["id"], c["found"]) for c in self.ask("GET", "/api/conversations", {"text": text})]
        self.assertEqual(find("100%"), [(a, "")])
        self.assertEqual(find("RENT flat")[0][0], b)
        self.assertIn("rent of the flat", find("rent flat")[0][1])
        self.assertEqual(find("rent garden"), [])
        self.assertEqual(len(self.ask("GET", "/api/conversations")), 2)
        places = [r["place"] for r in self.ask("GET", "/api/search", {"q": "rent"})]
        self.assertIn(f"chat/{b}", places)

    def test_files_are_found_too(self):
        file = self.app.files.add("lease.txt", b"The notice is three months.")["id"]
        self.assertEqual([r["title"] for r in self.ask("GET", "/api/search", {"q": "three months"})], ["lease.txt"])
        self.assertEqual(self.ask("GET", "/api/search", {"q": "lease"})[0]["place"], f"files/{file}")

    def test_the_ai_looks_into_earlier_chats(self):
        old = self.talk("My landlord is Mr. Brown, and the rent is 900")
        now = self.app.chat.create(self.model)["id"]
        said = self.say(
            now,
            "Who is my landlord? We spoke about it",
            'LOOK {"what": "my_chats", "text": "landlord"}',
            "Mr. Brown [1].",
        )
        self.assertIn("Mr. Brown", said[-1]["content"])
        self.assertIn("Earlier chats: 1 found", said[-1]["content"], "the present conversation is not one of them")
        said = self.say(now, "Show me that one", 'LOOK {"what": "my_chats", "item": 1}', "Here.")
        self.assertIn("Person, ", said[-1]["content"])
        self.assertEqual(self.app.chat.get(now)["messages"][1]["work"]["refs"]["1"][:2], ["chat", old])


class AgainTests(TalkCase):
    def test_a_question_that_is_asked_in_another_way_replaces_what_came_after(self):
        chat = self.talk("One", "Two", "Three")
        second = [m for m in self.app.chat.get(chat)["messages"] if m["content"] == "Two"][0]["id"]
        sent = self.say(chat, "Another two", "Better.", instead=second)
        self.assertEqual([m["content"] for m in sent[1:]], ["One", "Fine.", "Another two"])
        self.assertEqual(
            [m["content"] for m in self.app.chat.get(chat)["messages"]], ["One", "Fine.", "Another two", "Better."]
        )

    def test_nothing_is_lost_when_the_model_refuses(self):
        chat = self.talk("One")
        self.fake.__exit__()
        self.online(lambda r: (401, {"error": "no"}, {}))
        first = self.app.chat.get(chat)["messages"][0]["id"]
        with self.assertRaises(AppError):
            list(self.app.chat.send(chat, self.model, "x", instead=first))
        self.assertEqual([m["content"] for m in self.app.chat.get(chat)["messages"]], ["One", "Fine."])

    def test_only_an_own_question_of_this_conversation(self):
        chat, other = self.talk("One"), self.talk("Other")
        answer, foreign = self.app.chat.get(chat)["messages"][1]["id"], self.app.chat.get(other)["messages"][0]["id"]
        for wrong in (answer, foreign, 999999, "x", "1 OR 1=1"):
            with self.assertRaises(NotFound):
                list(self.app.chat.send(chat, self.model, "x", instead=wrong))
        self.assertEqual(len(self.app.chat.get(chat)["messages"]), 2)
        self.assertEqual(len(self.app.chat.get(other)["messages"]), 2)
        list(self.app.chat.send(chat, self.model, "And now", instead=None))

    def test_the_numbers_of_removed_answers_are_forgotten(self):
        self.app.projects.create({"name": "Payments", "code": "PAY"})
        chat = self.app.chat.create(self.model)["id"]
        self.say(chat, "Show projects", 'LOOK {"what": "projects"}', "Payments [1].")
        first = self.app.chat.get(chat)["messages"][0]["id"]
        self.say(chat, "Hello", "Hi [1].", instead=first)
        self.assertEqual(self.app.chat.get(chat)["messages"][-1]["work"]["refs"], {})


class FolderTests(TalkCase):
    def test_instructions_and_files_count_in_every_conversation_of_the_folder(self):
        folder = self.ask("POST", "/api/folders", {"name": "Move", "instructions": "Answer like a pirate."})["id"]
        file = self.app.files.add("dates.txt", b"The van comes on 3 June.")["id"]
        self.ask("PUT", "/api/my-files/" + file, {"folder": folder})
        inside = self.app.chat.create(self.model, folder)["id"]
        sent = self.say(inside, "When does the van come?")
        self.assertIn("Answer like a pirate.", sent[0]["content"])
        self.assertIn("The van comes on 3 June.", sent[-1]["content"])
        self.assertEqual(
            self.app.chat.get(inside)["messages"][0]["files"], [], "the message itself did not bring the file"
        )
        sent = self.say(self.app.chat.create(self.model)["id"], "When does the van come?")
        self.assertNotIn("pirate", json.dumps(sent))
        self.assertNotIn("3 June", json.dumps(sent))
        room = self.ask("POST", "/api/room", {"model": self.model, "text": "x", "folder": folder})["used"]
        self.assertGreater(room, self.ask("POST", "/api/room", {"model": self.model, "text": "x"})["used"])

    def test_moving_and_removing(self):
        folder, chat = self.app.chat.save_folder({"name": "A"})["id"], self.talk("Hi")
        file = self.app.files.add("a.txt", b"x")["id"]
        self.ask("PUT", "/api/my-files/" + file, {"folder": folder})
        self.ask("PUT", "/api/conversations/" + chat, {"folder": folder, "pinned": True})
        self.assertEqual(
            {k: self.app.chat.list()[0][k] for k in ("folder_id", "pinned", "title")},
            {"folder_id": folder, "pinned": 1, "title": "Hi"},
        )
        self.assertEqual([f["name"] for f in self.ask("GET", "/api/folders")[0]["files"]], ["a.txt"])
        self.ask("PUT", "/api/folders/" + folder, {"name": "B"})
        self.ask("DELETE", "/api/folders/" + folder)
        self.assertEqual(
            (
                self.app.chat.list()[0]["folder_id"],
                self.app.files.get(file)["folder_id"],
                self.ask("GET", "/api/folders"),
            ),
            (None, None, []),
        )

    def test_limits(self):
        with self.assertRaisesRegex(AppError, "Enter a name"):
            self.app.chat.save_folder({"name": " "})
        with self.assertRaisesRegex(AppError, "6,000 letters"):
            self.app.chat.save_folder({"name": "A", "instructions": "x" * 6001})
        folder = self.app.chat.save_folder({"name": "A"})["id"]
        with self.app.db.write() as db:
            db.executemany(
                "INSERT INTO files(id,person_id,name,type,size,stored_id,folder_id,created) VALUES(?,'local','x','text/plain',1,'',?,1)",
                [(f"{n:032x}", folder) for n in range(40)],
            )
        with self.assertRaisesRegex(AppError, "up to 40 files"):
            self.ask("PUT", "/api/my-files/" + self.app.files.add("a.txt", b"x")["id"], {"folder": folder})
        for path, body in (
            ("/api/conversations/" + self.talk("x"), {"folder": "0" * 32}),
            ("/api/my-files/" + f"{1:032x}", {"folder": "0" * 32}),
        ):
            with self.assertRaises(NotFound):
                self.ask("PUT", path, body)

    def test_a_folder_with_many_large_files_still_fits(self):
        folder = self.app.chat.save_folder({"name": "A", "instructions": "y " * 2900})["id"]
        for n in range(12):
            self.app.files.put_in(self.app.files.add(f"{n}.txt", (f"word{n} " * 50_000).encode())["id"], folder)
        small = self.add_model(name="Small", context=8192, max_output=1024)
        for model in (self.model, small):
            chat = self.app.chat.create(model, folder)["id"]
            list(self.app.chat.send(chat, model, "What is in word7?"))
            sent = self.fake.requests[-1]["json"]["messages"]
            self.assertIn("7.txt", sent[-1]["content"])


class ShareTests(TalkCase):
    def test_a_copy_goes_to_the_team_and_the_rest_stays(self):
        self.app.projects.create({"name": "Payments", "code": "PAY"})
        chat = self.app.chat.create(self.model)["id"]
        self.say(chat, "Show projects", 'LOOK {"what": "projects"}', "Payments [1].")
        made = self.ask("POST", f"/api/conversations/{chat}/share", {"team": access.PERSONAL_TEAM})["id"]
        self.say(chat, "A secret question")
        found = self.app.day.open(made)
        self.assertTrue(found["shared"])
        self.assertIn("\n\nPayments.", found["content"]["text"])  # the name once, and not "Payments (Payments)"
        self.assertNotIn("secret question", found["content"]["text"])
        with self.assertRaisesRegex(AppError, "Choose a team"):
            self.ask("POST", f"/api/conversations/{chat}/share", {})


if __name__ == "__main__":
    unittest.main()
