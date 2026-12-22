import unittest

from support import Sandbox

from daily_tracker import todos

DAILY = "Daily/2026/2026-12-21.md"


class Todos(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()

    def listed(self) -> list[dict]:
        code, data = self.dt_json("todo", "list")
        self.assertEqual(code, 0, data)
        return data["todos"]

    def done(self, ref: str) -> dict:
        code, data = self.dt_json("todo", "done", ref)
        self.assertEqual(code, 0, data)
        return data["done"][0]

    def test_whose_and_where(self):
        self.write(DAILY, "---\nx: '- [ ] not this'\n---\n## Todos\n- [ ] mine\n- [x] ticked\n"
                          "- [ ] @alex theirs\n- [ ] @me, @alex: shared\n- [ ] ask @alex about it\n"
                          "1. [ ] numbered\n  * [ ] nested\n```\n- [ ] in code\n```\n- [ ]\n")
        self.write("Meetings/2026/2026-12-01 Retro.md", "## Action Items\n- [ ] older\n")
        self.write("Meetings/2026/2026-12-01 Retro (Conflicted copy x).md", "- [ ] copy\n")
        self.write("Elsewhere/mine.md", "- [ ] not a tracker note\n")
        self.assertEqual([t["text"] for t in self.listed()],
                         ["older", "mine", "@me, @alex: shared", "ask @alex about it",
                          "numbered", "nested"])

    def test_dated_todos_come_first_and_overdue_is_marked(self):
        self.write(DAILY, "- [ ] no date\n- [ ] later 📅 2027-01-05\n- [ ] late 📅 2026-12-01\n")
        found = self.listed()
        self.assertEqual([t["text"].split()[0] for t in found], ["late", "later", "no"])
        self.assertEqual([t["overdue"] for t in found], [True, False, False])
        _, out = self.dt("todo")
        self.assertIn("1  late  (due 2026-12-01, overdue)", out)

    def test_done_ticks_only_the_box(self):
        before = "## Todos\r\n- [ ] a  [ ] b\r\n- [ ] second\r\n\ttail"
        self.write(DAILY, before)
        self.listed()
        self.done("1")
        self.assertEqual(self.read(DAILY), before.replace("- [ ] a", "- [x] a"))

    def test_number_still_means_the_same_line_after_it_moved(self):
        self.write(DAILY, "- [ ] first\n- [ ] second\n")
        self.listed()
        self.write(DAILY, "new line\n- [ ] new todo\n- [ ] second\n- [ ] first\n")
        self.assertEqual(self.done("2")["text"], "second")
        self.assertIn("- [x] second", self.read(DAILY))
        self.assertEqual(self.done("1")["text"], "first")

    def test_of_two_equal_lines_the_listed_one_is_ticked(self):
        self.write(DAILY, "- [ ] water\nx\n- [ ] water\n")
        self.listed()
        self.done("2")
        self.assertEqual(self.read(DAILY), "- [ ] water\nx\n- [x] water\n")

    def test_done_by_id_and_several_at_once(self):
        self.write(DAILY, "- [ ] a\n- [ ] b\n- [ ] c\n")
        first = self.listed()[0]["id"]
        self.done(first)
        code, data = self.dt_json("todo", "done", "2", "3")
        self.assertEqual((code, [d["text"] for d in data["done"]]), (0, ["b", "c"]))
        self.assertEqual(self.listed(), [])

    def test_done_without_a_listing(self):
        self.write(DAILY, "- [ ] a\n")
        self.assertEqual(self.done("1")["text"], "a")

    def test_a_changed_todo_is_not_guessed(self):
        self.write(DAILY, "- [ ] ship the thing\n")
        self.listed()
        self.write(DAILY, "- [ ] ship the other thing\n")
        before = self.snapshot()
        for ref, error in (("1", "todo_changed"), ("7", "no_such_todo"),
                           ("0123456789ab", "no_such_todo")):
            code, data = self.dt_json("todo", "done", ref)
            self.assertEqual((code, data["error"]["code"]), (1, error))
        self.assertEqual(self.snapshot(), before)

    def test_words_that_start_with_done_are_a_todo(self):
        code, _ = self.dt("todo", "done", "with", "the", "report?")
        self.assertEqual(code, 0)
        self.assertEqual(self.listed()[0]["text"], "done with the report?")
        self.assertEqual(self.dt_json("todo", "done")[1]["error"]["code"], "bad_option")

    def test_handles(self):
        self.assertTrue(todos.is_mine("@Sam. please", ["@sam"]))
        self.assertFalse(todos.is_mine("@samuel please", ["@sam"]))


if __name__ == "__main__":
    unittest.main()
