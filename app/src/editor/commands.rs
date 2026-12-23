//! The editing commands (plan §11). Each one reads the text and returns a single change,
//! so that it is one step to undo. Line endings are the file's own.

use std::ops::Range;

use rune::TextEdit;

use super::style::{Analysis, CodeBlock, Line, is_tag_char, line_at, lines};

/// Replace the bytes `at` with `with`, then select `select` (anchor, focus) in the new text.
#[derive(Clone, Debug, PartialEq)]
pub struct Change {
    pub at: Range<usize>,
    pub with: String,
    pub select: (usize, usize),
}

impl Change {
    fn caret(at: Range<usize>, with: impl Into<String>, caret: usize) -> Change {
        Change { at, with: with.into(), select: (caret, caret) }
    }

    pub fn apply(&self, edit: &mut TextEdit) {
        edit.undo_group(|edit| {
            edit.set_selection(self.at.start, self.at.end);
            edit.insert(&self.with);
            edit.set_selection(self.select.0, self.select.1);
        });
    }
}

/// The file's line ending, by the rule `dt` uses.
pub fn eol(doc: &str) -> &'static str {
    let crlf = doc.matches("\r\n").count();
    if crlf > 0 && crlf * 2 >= doc.matches('\n').count() { "\r\n" } else { "\n" }
}

/// Pasted or inserted text with the file's line endings.
pub fn with_eol(text: &str, eol: &str) -> String {
    text.replace("\r\n", "\n").replace('\r', "\n").replace('\n', eol)
}

fn word_at(doc: &str, at: usize) -> Range<usize> {
    let word = |c: char| c.is_alphanumeric() || c == '_';
    let start = doc[..at].char_indices().rev().take_while(|&(_, c)| word(c)).last().map_or(at, |(i, _)| i);
    let end = at + doc[at..].chars().take_while(|&c| word(c)).map(char::len_utf8).sum::<usize>();
    start..end
}

/// The selection without the spaces and line ends at its edges.
fn trimmed(doc: &str, sel: Range<usize>) -> Range<usize> {
    let text = &doc[sel.clone()];
    let start = sel.start + (text.len() - text.trim_start().len());
    let end = start + text.trim().len();
    if start >= end { sel.start..sel.start } else { start..end }
}

/// How many `c` run up to `at`, going back.
fn run_before(doc: &str, at: usize, c: char) -> usize {
    doc[..at].chars().rev().take_while(|&x| x == c).count()
}

fn run_after(doc: &str, at: usize, c: char) -> usize {
    doc[at..].chars().take_while(|&x| x == c).count()
}

/// Whether a run of `n` marker characters already includes `marker`. `***` holds both
/// bold and italic; `**` holds bold only.
fn holds(marker: &str, n: usize) -> bool {
    match marker {
        "*" => n % 2 == 1,
        _ => n >= marker.len(),
    }
}

/// Bold, italic, code and strike-through: wraps the selection or the word at the cursor,
/// and unwraps it when it already is.
pub fn toggle_inline(doc: &str, sel: Range<usize>, marker: &str) -> Change {
    let c = marker.chars().next().unwrap_or('*');
    let n = marker.len();
    let mut sel = trimmed(doc, sel);
    if sel.is_empty() {
        sel = word_at(doc, sel.start);
    }
    let text = &doc[sel.clone()];
    // Markers around the selection.
    let outer = run_before(doc, sel.start, c).min(run_after(doc, sel.end, c));
    if holds(marker, outer) {
        let at = sel.start - n..sel.end + n;
        return Change { at, with: text.to_string(), select: (sel.start - n, sel.end - n) };
    }
    // Markers inside it.
    let inner = run_after(text, 0, c).min(run_before(text, text.len(), c));
    if text.len() >= 2 * n && holds(marker, inner) {
        let with = text[n..text.len() - n].to_string();
        let select = (sel.start, sel.start + with.len());
        return Change { at: sel, with, select };
    }
    let with = format!("{marker}{text}{marker}");
    let select = (sel.start + n, sel.end + n);
    Change { at: sel, with, select }
}

fn is_url(text: &str) -> bool {
    (text.starts_with("http://") || text.starts_with("https://")) && !text.chars().any(char::is_whitespace)
}

pub fn link(doc: &str, sel: Range<usize>) -> Change {
    let mut sel = trimmed(doc, sel);
    if sel.is_empty() {
        sel = word_at(doc, sel.start);
    }
    let text = &doc[sel.clone()];
    if is_url(text) {
        let caret = sel.start + 1;
        return Change::caret(sel.clone(), format!("[]({text})"), caret);
    }
    let caret = if text.is_empty() { sel.start + 1 } else { sel.start + text.len() + 3 };
    let with = format!("[{text}]()");
    Change::caret(sel, with, caret)
}

/// The lines the selection touches. A selection that ends at the start of a line leaves
/// that line out.
fn selected_lines(all: &[Line], sel: &Range<usize>) -> Range<usize> {
    let first = line_at(all, sel.start);
    let mut last = line_at(all, sel.end);
    if last > first && all[last].start == sel.end {
        last -= 1;
    }
    first..last + 1
}

/// Rewrites each selected line with `f`, which returns the new line and how much its
/// start grew. The cursor keeps its place in the text.
fn each_line(doc: &str, sel: Range<usize>, f: impl Fn(&str) -> (String, isize)) -> Change {
    let all = lines(doc);
    let span = selected_lines(&all, &sel);
    let at = all[span.start].start..all[span.end - 1].end;
    let mut with = String::new();
    let mut first_shift = 0;
    let mut last_len = 0;
    for n in span.clone() {
        let line = all[n];
        let (new, shift) = f(line.text(doc));
        if n == span.start {
            first_shift = shift;
        }
        last_len = new.len();
        with.push_str(&new);
        if n + 1 < span.end {
            with.push_str(&doc[line.end..line.next]);
        }
    }
    let select = if sel.is_empty() {
        let offset = (sel.start - at.start) as isize + first_shift;
        let caret = at.start + offset.clamp(0, last_len as isize) as usize;
        (caret, caret)
    } else {
        (at.start, at.start + with.len())
    };
    Change { at, with, select }
}

fn indent_of(line: &str) -> &str {
    &line[..line.len() - line.trim_start_matches([' ', '\t']).len()]
}

/// Sets the selected lines to a heading of `level`, or back to text if they are one.
pub fn heading(doc: &str, sel: Range<usize>, level: usize) -> Change {
    each_line(doc, sel, |line| {
        let hashes = line.len() - line.trim_start_matches('#').len();
        let old = if hashes > 0 && line[hashes..].starts_with(' ') { hashes + 1 } else { 0 };
        let bare = &line[old..];
        let mark = if old == level + 1 { String::new() } else { format!("{} ", "#".repeat(level)) };
        let shift = mark.len() as isize - old as isize;
        (format!("{mark}{bare}"), shift)
    })
}

/// A list line cut into indent, marker (bullet or number, with its spaces and box) and text.
struct Item<'a> {
    indent: &'a str,
    bullet: &'a str,
    /// The space or `x` of a checkbox.
    check: Option<char>,
    text: &'a str,
}

fn item(line: &str) -> Option<Item<'_>> {
    let indent = indent_of(line);
    let rest = &line[indent.len()..];
    let digits = rest.len() - rest.trim_start_matches(|c: char| c.is_ascii_digit()).len();
    let bullet_len =
        if digits > 0 && digits < 10 && (rest[digits..].starts_with(". ") || rest[digits..].starts_with(") ")) {
            digits + 2
        } else if rest.starts_with("- ") || rest.starts_with("* ") || rest.starts_with("+ ") {
            2
        } else {
            return None;
        };
    let (bullet, mut text) = rest.split_at(bullet_len);
    let mut check = None;
    let b = text.as_bytes();
    if b.len() >= 3
        && b[0] == b'['
        && matches!(b[1], b' ' | b'x' | b'X')
        && b[2] == b']'
        && matches!(b.get(3), None | Some(b' '))
    {
        check = Some(b[1] as char);
        text = &text[b.len().min(4)..];
    }
    Some(Item { indent, bullet, check, text })
}

/// Makes the selected lines tasks, or ticks and unticks the ones that are.
pub fn checkbox(doc: &str, sel: Range<usize>) -> Change {
    each_line(doc, sel, |line| match item(line) {
        Some(Item { indent, bullet, check: Some(mark), text }) => {
            let next = if mark == ' ' { 'x' } else { ' ' };
            let gap = if text.is_empty() && !line.ends_with(' ') { "" } else { " " };
            (format!("{indent}{bullet}[{next}]{gap}{text}"), 0)
        }
        Some(Item { indent, bullet, check: None, text }) => (format!("{indent}{bullet}[ ] {text}"), 4),
        None => {
            let indent = indent_of(line);
            (format!("{indent}- [ ] {}", &line[indent.len()..]), 6)
        }
    })
}

/// Ticks or unticks the box whose space or `x` is at `mark`, leaving the cursor where it is.
pub fn toggle_box(doc: &str, sel: (usize, usize), mark: usize) -> Change {
    let next = if doc[mark..].starts_with(' ') { "x" } else { " " };
    Change { at: mark..mark + 1, with: next.to_string(), select: sel }
}

/// Puts the selected lines in a code block, or takes the block the cursor is in apart.
pub fn code_fence(doc: &str, sel: Range<usize>, analysis: &Analysis) -> Change {
    let eol = eol(doc);
    let all = lines(doc);
    if let Some(block) = analysis.blocks.iter().find(|b| b.scope.start <= sel.start && sel.end <= b.scope.end) {
        let at = block.scope.clone();
        let code = &doc[block.code.clone()];
        let code = code.strip_suffix(eol).or_else(|| code.strip_suffix('\n')).unwrap_or(code);
        let caret = at.start + sel.start.saturating_sub(block.code.start).min(code.len());
        return Change::caret(at, code, doc[..].floor_char_boundary(caret));
    }
    let span = selected_lines(&all, &sel);
    let at = all[span.start].start..all[span.end - 1].end;
    let body = &doc[at.clone()];
    let with = format!("```{eol}{body}{eol}```");
    let caret = at.start + 3 + eol.len() + sel.start.saturating_sub(at.start).min(body.len());
    Change::caret(at, with, caret)
}

/// The indent step in a code block: what the block already uses, else four spaces for
/// languages that care, else a tab.
fn unit(doc: &str, at: usize, analysis: &Analysis) -> &'static str {
    let Some(block) = analysis.blocks.iter().find(|b| b.code.start <= at && at <= b.code.end) else {
        return "\t";
    };
    let code = &doc[block.code.clone()];
    if code.lines().any(|l| l.starts_with('\t')) {
        "\t"
    } else if code.lines().any(|l| l.starts_with("  "))
        || matches!(block.lang.as_str(), "python" | "py" | "yaml" | "yml")
    {
        if code.lines().any(|l| l.starts_with("  ") && !l.starts_with("    ")) { "  " } else { "    " }
    } else {
        "\t"
    }
}

/// Tab and Shift+Tab.
pub fn indent(doc: &str, sel: Range<usize>, outdent: bool, analysis: &Analysis) -> Change {
    let unit = unit(doc, sel.start, analysis);
    let all = lines(doc);
    let line = all[line_at(&all, sel.start)];
    // In the middle of plain text, Tab types a step where the cursor is.
    if !outdent && sel.is_empty() && item(line.text(doc)).is_none() {
        return Change::caret(sel.clone(), unit, sel.start + unit.len());
    }
    each_line(doc, sel, |line| {
        if !outdent {
            return (format!("{unit}{line}"), unit.len() as isize);
        }
        let cut = if line.starts_with('\t') {
            1
        } else {
            let width = if unit == "\t" { 4 } else { unit.len() };
            line.len() - line.trim_start_matches(' ').len().max(line.len().saturating_sub(width))
        };
        (line[cut..].to_string(), -(cut as isize))
    })
}

/// The bullet of the next list item: numbers count up.
fn next_bullet(bullet: &str) -> String {
    let digits: String = bullet.chars().take_while(char::is_ascii_digit).collect();
    match digits.parse::<u64>() {
        Ok(n) => format!("{}{}", n + 1, &bullet[digits.len()..]),
        Err(_) => bullet.to_string(),
    }
}

/// Enter: continues lists, quotes and the indent of code.
pub fn enter(doc: &str, sel: Range<usize>, analysis: &Analysis) -> Change {
    let eol = eol(doc);
    let all = lines(doc);
    let line = all[line_at(&all, sel.start)];
    let before = &doc[line.start..sel.start.min(line.end)];
    let plain = |prefix: &str| {
        let with = format!("{eol}{prefix}");
        let caret = sel.start + with.len();
        Change::caret(sel.clone(), with, caret)
    };
    if analysis.blocks.iter().any(|b| b.code.start <= sel.start && sel.start < b.code.end.max(b.code.start + 1)) {
        return plain(indent_of(before));
    }
    let quote_len = before.len() - before.trim_start_matches(['>', ' ']).len();
    let quote = if before.trim_start().starts_with('>') { &before[..quote_len] } else { "" };
    let body = &line.text(doc)[quote.len()..];
    if let Some(found) = item(body) {
        let marker_len = body.len() - found.text.len();
        // Before or inside the marker, Enter only breaks the line.
        if before.len() < quote.len() + marker_len {
            return plain(quote);
        }
        // Enter on an empty item ends the list.
        if found.text.is_empty() && sel.is_empty() {
            return Change::caret(line.start..line.end, quote, line.start + quote.len());
        }
        let task = if found.check.is_some() { "[ ] " } else { "" };
        return plain(&format!("{quote}{}{}{task}", found.indent, next_bullet(found.bullet)));
    }
    if !quote.is_empty() {
        if body.trim().is_empty() && sel.is_empty() {
            return Change::caret(line.start..line.end, "", line.start);
        }
        return plain(quote);
    }
    plain(indent_of(before))
}

/// Enter with Shift: a new line and nothing else.
pub fn line_break(doc: &str, sel: Range<usize>) -> Change {
    let eol = eol(doc);
    let caret = sel.start + eol.len();
    Change::caret(sel, eol, caret)
}

/// The `#tag` being typed at the cursor: from the `#` to the cursor.
pub fn typed_tag(doc: &str, caret: usize, analysis: &Analysis) -> Option<Range<usize>> {
    if analysis.blocks.iter().any(|b| b.scope.start <= caret && caret <= b.scope.end) {
        return None;
    }
    if doc[caret..].chars().next().is_some_and(is_tag_char) {
        return None;
    }
    let before = &doc[..caret];
    let name = before.len() - before.trim_end_matches(is_tag_char).len();
    let hash = (caret - name).checked_sub(1)?;
    if !before[hash..].starts_with('#') {
        return None;
    }
    let opens = before[..hash].chars().next_back().is_none_or(|c| c.is_whitespace() || "([{,;>\"'".contains(c));
    let digits = name > 0 && before[hash + 1..].chars().all(|c| c.is_ascii_digit());
    (opens && !digits).then_some(hash..caret)
}

/// Puts the chosen tag in place of what was typed, with a space after it.
pub fn complete_tag(doc: &str, typed: Range<usize>, tag: &str) -> Change {
    let space = if doc[typed.end..].starts_with([' ', '\t']) { "" } else { " " };
    let with = format!("#{}{space}", tag.trim_start_matches('#'));
    let caret = typed.start + with.len() + if space.is_empty() { 1 } else { 0 };
    Change::caret(typed, with, caret)
}

/// Names the language on a fenced block's first line. None for an indented block.
pub fn fence_language(doc: &str, sel: (usize, usize), block: &CodeBlock, lang: &str) -> Option<Change> {
    let head = &doc[block.scope.start..];
    let line = &head[..head.find(['\r', '\n']).unwrap_or(head.len())];
    let fence = line.trim_start_matches([' ', '\t', '>']);
    let mark = fence.chars().next().filter(|c| matches!(c, '`' | '~'))?;
    let info = fence.trim_start_matches(mark);
    let at = block.scope.start + line.len() - info.len()..block.scope.start + line.len();
    let shift = |p: usize| {
        if p >= at.end { p - at.len() + lang.len() } else { p.min(at.start + lang.len()) }
    };
    Some(Change { select: (shift(sel.0), shift(sel.1)), with: lang.to_owned(), at })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::editor::style::analyze;

    /// `^` marks the cursor, or two of them the selection.
    fn parse(marked: &str) -> (String, Range<usize>) {
        let start = marked.find('^').unwrap();
        let mut doc = marked.replacen('^', "", 1);
        let end = doc.find('^').inspect(|&i| {
            doc.remove(i);
        });
        (doc, start..end.unwrap_or(start))
    }

    fn run(marked: &str, f: impl Fn(&str, Range<usize>) -> Change) -> String {
        let (doc, sel) = parse(marked);
        let change = f(&doc, sel);
        let mut edit = TextEdit::new(doc.clone());
        change.apply(&mut edit);
        let mut out = edit.text.clone();
        let (a, b) = edit.range();
        out.insert(b, '^');
        if a != b {
            out.insert(a, '^');
        }
        // One step undoes it.
        if out.replace('^', "") != doc {
            edit.undo();
            assert_eq!(edit.text, doc, "one undo restores {marked:?}");
        }
        out
    }

    fn inline(marked: &str, marker: &str) -> String {
        run(marked, |d, s| toggle_inline(d, s, marker))
    }

    #[test]
    fn inline_marks_toggle() {
        assert_eq!(inline("a ^word^ b", "**"), "a **^word^** b");
        assert_eq!(inline("a **^word^** b", "**"), "a ^word^ b");
        assert_eq!(inline("a ^**word**^ b", "**"), "a ^word^ b");
        assert_eq!(inline("wo^rd", "*"), "*^word^*");
        assert_eq!(inline("**^word^**", "*"), "***^word^***");
        assert_eq!(inline("***^word^***", "*"), "**^word^**");
        assert_eq!(inline("***^word^***", "**"), "*^word^*");
        assert_eq!(inline("x ^ y", "`"), "x `^` y");
        assert_eq!(inline("^spaced ^", "~~"), "~~^spaced^~~ ");
        assert_eq!(inline("é ^né^ é", "`"), "é `^né^` é");
    }

    #[test]
    fn links() {
        assert_eq!(run("see ^docs^", link), "see [docs](^)");
        assert_eq!(run("^https://x.test^", link), "[^](https://x.test)");
        assert_eq!(run("a ^", link), "a [^]()");
    }

    #[test]
    fn headings() {
        assert_eq!(run("Pl^an\n", |d, s| heading(d, s, 2)), "## Pl^an\n");
        assert_eq!(run("## Pl^an", |d, s| heading(d, s, 2)), "Pl^an");
        assert_eq!(run("## Pl^an", |d, s| heading(d, s, 3)), "### Pl^an");
        assert_eq!(run("^one\ntwo^\n", |d, s| heading(d, s, 1)), "^# one\n# two^\n");
    }

    #[test]
    fn checkboxes() {
        let c = |m: &str| run(m, checkbox);
        assert_eq!(c("do ^it"), "- [ ] do ^it");
        assert_eq!(c("- do ^it"), "- [ ] do ^it");
        assert_eq!(c("- [ ] do ^it"), "- [x] do ^it");
        assert_eq!(c("  - [x] do ^it\r\n"), "  - [ ] do ^it\r\n");
        assert_eq!(c("- [ ]^"), "- [x]^");
        let change = toggle_box("- [ ] a", (7, 7), 3);
        assert_eq!((change.at.clone(), change.with.as_str(), change.select), (3..4, "x", (7, 7)));
    }

    fn fence(marked: &str) -> String {
        run(marked, |d, s| code_fence(d, s, &analyze(d)))
    }

    #[test]
    fn code_fences() {
        assert_eq!(fence("^"), "```\n^\n```");
        assert_eq!(fence("a\r\n^ls\r\npwd^\r\n"), "a\r\n```\r\n^ls\r\npwd\r\n```\r\n");
        assert_eq!(fence("```sh\nl^s\n```\ntail"), "l^s\ntail");
    }

    fn tab(marked: &str, out: bool) -> String {
        run(marked, |d, s| indent(d, s, out, &analyze(d)))
    }

    #[test]
    fn indent_and_outdent() {
        assert_eq!(tab("- a^", false), "\t- a^");
        assert_eq!(tab("\t- a^", true), "- a^");
        assert_eq!(tab("plain^ text", false), "plain\t^ text");
        assert_eq!(tab("^a\nb^", false), "^\ta\n\tb^");
        assert_eq!(tab("```python\n^x = 1\n```", false), "```python\n    ^x = 1\n```");
        assert_eq!(tab("```python\n    ^x\n```", true), "```python\n^x\n```");
        assert_eq!(tab("      deep^", true), "  deep^");
        assert_eq!(tab("none^", true), "none^");
    }

    fn ent(marked: &str) -> String {
        run(marked, |d, s| enter(d, s, &analyze(d)))
    }

    #[test]
    fn enter_continues_what_the_line_is() {
        assert_eq!(ent("text^"), "text\n^");
        assert_eq!(ent("- one^"), "- one\n- ^");
        assert_eq!(ent("  * [x] done^"), "  * [x] done\n  * [ ] ^");
        assert_eq!(ent("9. nine^"), "9. nine\n10. ^");
        assert_eq!(ent("- on^e"), "- on\n- ^e");
        assert_eq!(ent("-^ one"), "-\n^ one");
        assert_eq!(ent("a\n- ^"), "a\n^");
        assert_eq!(ent("a\n- [ ] ^\nb"), "a\n^\nb");
        assert_eq!(ent("> quoted^"), "> quoted\n> ^");
        assert_eq!(ent("> ^"), "^");
        assert_eq!(ent("> - in^"), "> - in\n> - ^");
        assert_eq!(ent("```\n    x^\n```"), "```\n    x\n    ^\n```");
        assert_eq!(ent("```\n- x^\n```"), "```\n- x\n^\n```");
    }

    #[test]
    fn new_lines_use_the_files_ending() {
        assert_eq!(ent("- a^\r\n- b\r\n"), "- a\r\n- ^\r\n- b\r\n");
        assert_eq!(run("a^\r\nb", line_break), "a\r\n^\r\nb");
        assert_eq!(eol("no newline"), "\n");
        assert_eq!(with_eol("a\nb\r\nc\rd", "\r\n"), "a\r\nb\r\nc\r\nd");
    }

    #[test]
    fn tags_are_completed() {
        let find = |m: &str| {
            let (doc, sel) = parse(m);
            typed_tag(&doc, sel.start, &analyze(&doc)).map(|r| doc[r].to_string())
        };
        assert_eq!(find("tune #per^").as_deref(), Some("#per"));
        assert_eq!(find("#^").as_deref(), Some("#"));
        assert_eq!(find("a#per^"), None);
        assert_eq!(find("#12^"), None);
        assert_eq!(find("#per^f"), None);
        assert_eq!(find("`#per^`"), None);
        assert_eq!(find("```\n#per^\n```"), None);
        assert_eq!(run("a #per^", |d, s| complete_tag(d, 2..s.start, "performance")), "a #performance ^");
        assert_eq!(run("#per^ x", |d, s| complete_tag(d, 0..s.start, "perf")), "#perf ^x");
    }
}
