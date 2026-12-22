import unittest

from support import Sandbox

from daily_tracker import registry, resources, vault
from daily_tracker.errors import DtError

REGISTRY = "daily-tracker/note-types.md"
SHIPPED = (resources.folder("defaults") / REGISTRY).read_text(encoding="utf-8")


class Flexibility(Sandbox):
    def test_a_new_note_type_and_entry_kind_need_no_code(self):
        self.init()
        text = self.read(REGISTRY).replace("entry_kinds:\n", (
            '  decision:\n'
            '    folder: "Decisions/{yyyy}"\n'
            '    filename: "{date} {title}"\n'
            '    template: decision.md\n'
            '    link_from: {note: daily, section: Log, format: "- {time} decided: {link}"}\n'
            'entry_kinds:\n'
            '  win: {note: daily, section: Wins, format: "- {time} {text}", prefix: "w:"}\n'))
        text = text.replace("Todos, Log, Thoughts", "Todos, Log, Wins, Thoughts")
        self.write(REGISTRY, text)
        self.write("daily-tracker/templates/decision.md", "# {{title}}\n\n## Why\n")

        code, data = self.dt_json("registry")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["note_types"]["decision"]["folder"], "Decisions/{yyyy}")
        self.assertEqual(data["entry_kinds"]["win"]["prefix"], "w:")

        context = self.ctx()
        note = vault.create_note(context, "decision", "Use one queue")
        self.assertEqual(note.path, "Decisions/2026/2026-12-21 Use one queue.md")
        created = self.read(note.path)
        for line in ("type: decision", "date: 2026-12-21", "week: 2026-W52", "- decision"):
            self.assertIn(line, created)

        kind = registry.load(self.vault).entry_kinds["win"]
        daily = registry.load(self.vault).note_type(kind.note)
        path = vault.ensure_note(context, kind.note).path
        vault.append_entry(context, path, kind.section, "- 16:00 shipped", daily.sections)
        self.assertIn("## Wins\n- 16:00 shipped\n\n## Thoughts", self.read(path))


class Parsing(unittest.TestCase):
    def test_shipped_registry(self):
        types = registry.parse(SHIPPED)
        self.assertEqual(list(types.note_types),
                         ["daily", "meeting", "snippet", "note", "weekly"])
        self.assertEqual(list(types.entry_kinds), ["log", "todo", "thought"])
        for note in types.note_types.values():
            self.assertTrue((resources.folder("defaults") / "daily-tracker/templates"
                             / note.template).is_file())

    def test_mistakes_are_refused(self):
        mistakes = {
            "folder leaves the vault": ('"Notes/{yyyy}"', '"../Notes"'),
            "hidden folder": ('"Notes/{yyyy}"', '".notes"'),
            "folder in a filename": ('"{iso_week}"', '"a/{iso_week}"'),
            "unknown placeholder": ('"{iso_week}"', '"{month}"'),
            "template outside": ("template: note.md", "template: ../note.md"),
            "duplicate prefix": ('prefix: "th:"', 'prefix: "t:"'),
            "two defaults": ('prefix: "t:"}', 'prefix: "t:", default: true}'),
            "no default": (", default: true", ""),
            "unknown note": ("log: {note: daily", "log: {note: diary"),
            "unknown section": ('section: Log, format: "- {time} {text}"',
                                'section: Lost, format: "- {time} {text}"'),
            "unknown link section": ("section: Meetings, format", "section: Lost, format"),
            "generated section": ("section: Todos", "section: Tags"),
            "bad link": ("link_from: {note: daily", "link_from: {note: diary"),
            "link note is a list": ("link_from: {note: daily", "link_from: {note: [daily]"),
            "no block": ("```yaml daily-tracker", "```yaml"),
        }
        for name, (old, new) in mistakes.items():
            with self.subTest(mistake=name):
                self.assertIn(old, SHIPPED)
                with self.assertRaises(DtError) as caught:
                    registry.parse(SHIPPED.replace(old, new, 1))
                self.assertEqual(caught.exception.code, "bad_registry")


if __name__ == "__main__":
    unittest.main()
