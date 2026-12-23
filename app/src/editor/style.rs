//! Live preview: what to hide, restyle and fill. It reads the Markdown and never changes it.
//!
//! `analyze` depends only on the text, so it is kept until the text changes. `decorate`
//! adds what depends on where the cursor is and on the theme.

use std::ops::Range;

use daily_tracker_theme::{editor_text, space};
use pulldown_cmark::{CodeBlockKind, Event, Options, Parser, Tag, TagEnd};
use rune::{El, LineFill, Span};
use rune_kit::Kit;
use rune_kit::syntax::{Highlighter, Paint, SyntaxTheme};

/// The colour of a run of text.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum Ink {
    #[default]
    Base,
    Accent,
    Muted,
    Syntax(Paint),
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum Back {
    #[default]
    None,
    Tag,
    Highlight,
}

/// How a run of text looks. Runs that overlap are merged.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Look {
    pub bold: bool,
    pub italic: bool,
    pub mono: bool,
    pub underline: bool,
    pub heading: u8,
    pub ink: Ink,
    pub back: Back,
}

impl Look {
    fn merge(&mut self, other: Look) {
        self.bold |= other.bold;
        self.italic |= other.italic;
        self.mono |= other.mono;
        self.underline |= other.underline;
        if other.heading != 0 {
            self.heading = other.heading;
        }
        if other.ink != Ink::Base {
            self.ink = other.ink;
        }
        if other.back != Back::None {
            self.back = other.back;
        }
    }
}

/// Bytes that are not drawn until the selection touches `scope`.
#[derive(Clone, Debug)]
struct Hide {
    range: Range<usize>,
    scope: Range<usize>,
}

/// Bytes drawn as something else until the selection touches `scope`.
#[derive(Clone, Debug)]
struct Swap {
    range: Range<usize>,
    with: &'static str,
    scope: Range<usize>,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum FillKind {
    Code,
    Quote,
    Callout,
    Warning,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Checkbox {
    /// From the list marker to the closing bracket.
    pub marker: Range<usize>,
    /// The space or `x` between the brackets.
    pub mark: usize,
    pub checked: bool,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Heading {
    pub line: Range<usize>,
    pub level: u8,
    pub title: String,
}

#[derive(Clone, Debug, PartialEq)]
pub struct CodeBlock {
    /// The whole block, fence lines included, without the last newline.
    pub scope: Range<usize>,
    /// The lines between the fences.
    pub code: Range<usize>,
    pub lang: String,
}

/// An "needs attention" block that `dt` wrote into a generated section.
#[derive(Clone, Debug, PartialEq)]
pub struct IssueBlock {
    pub id: String,
    /// From the warning's first line to the end of the marker line.
    pub scope: Range<usize>,
    /// Where the line that is left blank for the buttons starts.
    pub actions: usize,
}

/// What the text says, however it is drawn.
#[derive(Debug, Default)]
pub struct Analysis {
    looks: Vec<(Range<usize>, Look)>,
    hides: Vec<Hide>,
    swaps: Vec<Swap>,
    strikes: Vec<Range<usize>>,
    fills: Vec<(Range<usize>, FillKind)>,
    pub checkboxes: Vec<Checkbox>,
    pub headings: Vec<Heading>,
    pub blocks: Vec<CodeBlock>,
    pub issues: Vec<IssueBlock>,
}

/// One line: its bytes without the line ending, and where the next one starts.
#[derive(Clone, Copy, Debug)]
pub struct Line {
    pub start: usize,
    pub end: usize,
    pub next: usize,
}

impl Line {
    pub fn text<'a>(&self, doc: &'a str) -> &'a str {
        &doc[self.start..self.end]
    }
}

/// Every line, including the empty one after a final newline.
pub fn lines(doc: &str) -> Vec<Line> {
    let mut out = Vec::new();
    let mut start = 0;
    for part in doc.split_inclusive('\n') {
        let body = part.strip_suffix('\n').unwrap_or(part);
        let body = body.strip_suffix('\r').unwrap_or(body);
        out.push(Line { start, end: start + body.len(), next: start + part.len() });
        start += part.len();
    }
    if doc.is_empty() || doc.ends_with('\n') {
        out.push(Line { start, end: start, next: start });
    }
    out
}

/// The line that holds byte `at`.
pub fn line_at(lines: &[Line], at: usize) -> usize {
    lines.partition_point(|l| l.start <= at).saturating_sub(1)
}

fn bold() -> Look {
    Look { bold: true, ..Look::default() }
}

fn italic() -> Look {
    Look { italic: true, ..Look::default() }
}

fn mono() -> Look {
    Look { mono: true, ..Look::default() }
}

fn ink(ink: Ink) -> Look {
    Look { ink, ..Look::default() }
}

fn link() -> Look {
    Look { ink: Ink::Accent, underline: true, ..Look::default() }
}

struct Pass<'a> {
    doc: &'a str,
    lines: Vec<Line>,
    out: Analysis,
    /// Code, where Obsidian's own syntax means nothing.
    literal: Vec<Range<usize>>,
}

impl Pass<'_> {
    fn line(&self, at: usize) -> Line {
        self.lines[line_at(&self.lines, at)]
    }

    fn scope(&self, at: usize) -> Range<usize> {
        let line = self.line(at);
        line.start..line.end
    }

    fn look(&mut self, range: Range<usize>, look: Look) {
        if range.start < range.end {
            self.out.looks.push((range, look));
        }
    }

    /// Hides a marker unless the selection is on its line.
    fn hide(&mut self, range: Range<usize>) {
        if range.start < range.end {
            let scope = self.scope(range.start);
            self.out.hides.push(Hide { range, scope });
        }
    }

    /// `n` bytes at each end of `range` are markers; returns what is between them.
    fn wrapped(&mut self, range: Range<usize>, n: usize) -> Range<usize> {
        if range.len() < 2 * n {
            return range;
        }
        let inner = range.start + n..range.end - n;
        self.hide(range.start..inner.start);
        self.hide(inner.end..range.end);
        inner
    }

    fn run(&self, at: usize, c: u8) -> usize {
        self.doc.as_bytes()[at..].iter().take_while(|&&b| b == c).count()
    }

    fn heading(&mut self, range: Range<usize>, level: u8) {
        let line = self.line(range.start);
        self.look(line.start..line.end, Look { bold: true, heading: level, ..Look::default() });
        let text = &self.doc[range.start..line.end];
        let hashes = text.len() - text.trim_start_matches('#').len();
        let gap = text[hashes..].len() - text[hashes..].trim_start_matches([' ', '\t']).len();
        if hashes > 0 {
            self.hide(range.start..range.start + hashes + gap);
        }
        let title = text[hashes + gap..].trim_end_matches(['#', ' ', '\t']).to_string();
        self.out.headings.push(Heading { line: line.start..line.end, level, title });
    }

    fn code_block(&mut self, range: Range<usize>, lang: Option<String>) {
        let first = line_at(&self.lines, range.start);
        let last = line_at(&self.lines, range.end.saturating_sub(1).max(range.start));
        let open = self.lines[first];
        let close = self.lines[last];
        let scope = open.start..close.end;
        self.literal.push(scope.clone());
        let Some(lang) = lang else {
            // An indented block has no fences.
            self.look(scope.clone(), mono());
            self.out.fills.push((scope.clone(), FillKind::Code));
            self.out.blocks.push(CodeBlock { scope: scope.clone(), code: scope, lang: String::new() });
            return;
        };
        let fence = |line: &str| {
            let line = line.trim_start_matches([' ', '\t', '>']);
            line.starts_with("```") || line.starts_with("~~~")
        };
        let closed = last > first && fence(close.text(self.doc));
        let code_start = open.next.min(self.doc.len());
        let code_end = if closed { close.start } else { close.next };
        let code = code_start..code_end.max(code_start);
        self.look(open.start..scope.end, mono());
        if !code.is_empty() {
            let source = &self.doc[code.clone()];
            let lang = (!lang.is_empty()).then_some(lang.as_str());
            for (r, paint) in Highlighter::default().highlight(lang, source).iter().cloned() {
                self.look(code.start + r.start..code.start + r.end, ink(Ink::Syntax(paint)));
            }
        }
        // Fence lines take no room until the cursor is in the block.
        if code.start > open.start {
            self.out.hides.push(Hide { range: open.start..code.start, scope: scope.clone() });
        }
        if closed {
            self.out.hides.push(Hide { range: close.start..close.next, scope: scope.clone() });
        }
        self.out.fills.push((code.clone(), FillKind::Code));
        self.out.blocks.push(CodeBlock { scope, code, lang });
    }

    fn markdown(&mut self) {
        let mut options = Options::empty();
        options.insert(Options::ENABLE_TABLES);
        options.insert(Options::ENABLE_STRIKETHROUGH);
        let doc = self.doc;
        // For each open link, where its text ends.
        let mut links: Vec<(Range<usize>, usize)> = Vec::new();
        for (event, range) in Parser::new_ext(doc, options).into_offset_iter() {
            if let Some(open) = links.last_mut()
                && !matches!(event, Event::End(TagEnd::Link | TagEnd::Image))
            {
                open.1 = open.1.max(range.end);
            }
            match event {
                Event::Start(Tag::Heading { level, .. }) => self.heading(range, level as u8),
                Event::Start(Tag::CodeBlock(kind)) => {
                    let lang = match kind {
                        CodeBlockKind::Indented => None,
                        CodeBlockKind::Fenced(info) => {
                            Some(info.split([' ', ',', '{']).next().unwrap_or("").to_string())
                        }
                    };
                    self.code_block(range, lang);
                }
                Event::Start(Tag::Strong) => {
                    let inner = self.wrapped(range, 2);
                    self.look(inner, bold());
                }
                Event::Start(Tag::Emphasis) => {
                    let inner = self.wrapped(range, 1);
                    self.look(inner, italic());
                }
                Event::Start(Tag::Strikethrough) => {
                    let n = self.run(range.start, b'~');
                    let inner = self.wrapped(range, n);
                    self.out.strikes.push(inner);
                }
                Event::Code(_) => {
                    self.literal.push(range.clone());
                    let n = self.run(range.start, b'`');
                    let inner = self.wrapped(range, n);
                    self.look(inner, mono());
                }
                Event::Start(Tag::Link { .. } | Tag::Image { .. }) => {
                    let start = range.start;
                    let opening = if doc[start..].starts_with('!') { 2 } else { 1 };
                    links.push((range, start + opening));
                }
                Event::End(TagEnd::Link | TagEnd::Image) => {
                    let Some((whole, text_end)) = links.pop() else { continue };
                    let source = &doc[whole.clone()];
                    if source.starts_with("[[") || source.starts_with("![[") {
                        continue;
                    }
                    let opening = match source.as_bytes().first() {
                        Some(b'!') => 2,
                        Some(b'[' | b'<') => 1,
                        _ => 0,
                    };
                    let from = whole.start + opening;
                    let to = if source.starts_with('<') { whole.end - 1 } else { text_end.min(whole.end) };
                    self.hide(whole.start..from);
                    self.hide(to..whole.end);
                    self.look(from..to, link());
                    // A URL is not a place for tags or wikilinks.
                    self.literal.push(to..whole.end);
                }
                Event::Start(Tag::Table(_)) => self.look(range, mono()),
                Event::Html(_) | Event::InlineHtml(_) => self.html(range),
                _ => {}
            }
        }
    }

    /// Comments are not drawn; other HTML is shown dimmed, as the text it is.
    fn html(&mut self, range: Range<usize>) {
        let source = &self.doc[range.clone()];
        self.literal.push(range.clone());
        if !source.trim_start().starts_with("<!--") {
            self.look(range, ink(Ink::Muted));
            return;
        }
        let mut at = range.start;
        for part in source.split_inclusive('\n') {
            let body = part.trim_end_matches(['\n', '\r']);
            self.look(at..at + body.len(), ink(Ink::Muted));
            self.hide(at..at + body.len());
            at += part.len();
        }
    }

    fn is_literal(&self, at: usize) -> bool {
        let n = self.literal.partition_point(|r| r.start <= at);
        self.literal[..n].iter().rev().take(4).any(|r| r.contains(&at))
    }

    /// Lists, checkboxes and quotes, which are about where a line starts.
    fn blocks_by_line(&mut self) {
        let doc = self.doc;
        let mut quote: Option<(usize, usize, FillKind)> = None;
        for n in 0..self.lines.len() {
            let line = self.lines[n];
            let body = line.text(doc);
            let in_code = self.out.blocks.iter().any(|b| b.scope.contains(&line.start));
            let indent = body.len() - body.trim_start_matches([' ', '\t']).len();
            let rest = &body[indent..];
            let quoted = !in_code && rest.starts_with('>');
            if !quoted && let Some((start, end, kind)) = quote.take() {
                self.out.fills.push((start..end, kind));
            }
            if in_code {
                continue;
            }
            let mut at = line.start + indent;
            let mut rest = rest;
            if quoted {
                let mark = if rest.starts_with("> ") { 2 } else { 1 };
                let callout = rest[mark..].strip_prefix("[!").and_then(|r| r.split_once(']'));
                let kind = match (&quote, callout) {
                    (Some((_, _, kind)), _) => *kind,
                    (None, Some(_)) => FillKind::Callout,
                    (None, None) => FillKind::Quote,
                };
                let start = quote.map_or(line.start, |q| q.0);
                quote = Some((start, line.end, kind));
                self.hide(at..at + mark);
                at += mark;
                rest = &rest[mark..];
                if let Some((word, after)) = callout {
                    let tail = after.strip_prefix(['+', '-']).unwrap_or(after);
                    let tail = tail.trim_start_matches(' ');
                    let skip = 2 + word.len() + 1 + (after.len() - tail.len());
                    self.hide(at..at + skip);
                    self.look(at + skip..line.end, bold());
                }
            }
            self.list_item(at, rest, line);
        }
        if let Some((start, end, kind)) = quote {
            self.out.fills.push((start..end, kind));
        }
    }

    fn list_item(&mut self, at: usize, rest: &str, line: Line) {
        let mut chars = rest.chars();
        if !matches!(chars.next(), Some('-' | '*' | '+')) || !matches!(chars.next(), Some(' ') | None) {
            return;
        }
        let after = rest.get(2..).unwrap_or("");
        let mark = after.as_bytes().get(1).copied();
        let boxed = after.starts_with('[')
            && matches!(mark, Some(b' ' | b'x' | b'X'))
            && after[2..].starts_with(']')
            && matches!(after.as_bytes().get(3), Some(b' ') | None);
        if boxed {
            let checked = mark != Some(b' ');
            let marker = at..at + 5;
            self.out.checkboxes.push(Checkbox { marker: marker.clone(), mark: at + 3, checked });
            // Revealed only next to the box itself, so it stays a box while its text is typed.
            let with = if checked { "☑" } else { "☐" };
            self.out.swaps.push(Swap { range: marker.clone(), with, scope: marker });
            if checked {
                self.look(at + 6..line.end, ink(Ink::Muted));
            }
        } else if rest.starts_with("- ") || rest.starts_with("* ") || rest.starts_with("+ ") {
            self.out.swaps.push(Swap { range: at..at + 1, with: "•", scope: line.start..line.end });
        }
    }

    /// Wikilinks, embeds, tags, mentions, highlights and `%%` comments.
    fn obsidian(&mut self) {
        let doc = self.doc;
        self.literal.sort_by_key(|r| r.start);
        self.comments();
        for n in 0..self.lines.len() {
            let line = self.lines[n];
            let body = line.text(doc);
            self.wikilinks(line.start, body);
            self.marks(line.start, body);
            self.words(line.start, body);
        }
    }

    fn comments(&mut self) {
        let doc = self.doc;
        let marks: Vec<usize> = doc.match_indices("%%").map(|(i, _)| i).filter(|&i| !self.is_literal(i)).collect();
        for pair in marks.chunks(2) {
            let end = pair.get(1).map_or(doc.len(), |&e| e + 2);
            self.look(pair[0]..end, ink(Ink::Muted));
        }
    }

    fn wikilinks(&mut self, start: usize, body: &str) {
        let mut from = 0;
        while let Some(a) = body[from..].find("[[").map(|i| i + from) {
            let Some(b) = body[a + 2..].find("]]").map(|i| i + a + 2) else { break };
            from = b + 2;
            if self.is_literal(start + a) {
                continue;
            }
            let embed = body[..a].ends_with('!');
            let open = if embed { a - 1 } else { a };
            let target = &body[a + 2..b];
            // A table cell writes the pipe as `\|`.
            let label = target.find('|').map_or(a + 2, |i| a + 2 + i + 1);
            self.hide(start + open..start + label);
            self.hide(start + b..start + b + 2);
            self.look(start + label..start + b, link());
            self.literal_at(start + open..start + b + 2);
        }
    }

    fn literal_at(&mut self, range: Range<usize>) {
        let n = self.literal.partition_point(|r| r.start <= range.start);
        self.literal.insert(n, range);
    }

    fn marks(&mut self, start: usize, body: &str) {
        let mut from = 0;
        while let Some(a) = body[from..].find("==").map(|i| i + from) {
            let Some(b) = body[a + 2..].find("==").map(|i| i + a + 2) else { break };
            let inner = &body[a + 2..b];
            let spaced = inner.is_empty() || inner.starts_with(' ') || inner.ends_with(' ');
            if spaced || self.is_literal(start + a) || self.is_literal(start + b) {
                from = a + 2;
                continue;
            }
            from = b + 2;
            self.hide(start + a..start + a + 2);
            self.hide(start + b..start + b + 2);
            self.look(start + a + 2..start + b, Look { back: Back::Highlight, ..Look::default() });
        }
    }

    fn words(&mut self, start: usize, body: &str) {
        let mut before = ' ';
        let mut chars = body.char_indices().peekable();
        while let Some((i, c)) = chars.next() {
            let opens = before.is_whitespace() || "([{,;>\"'*_".contains(before);
            before = c;
            if !(opens && (c == '#' || c == '@')) || self.is_literal(start + i) {
                continue;
            }
            let mut end = i + 1;
            while let Some(&(j, w)) = chars.peek() {
                if !(is_tag_char(w)) {
                    break;
                }
                end = j + w.len_utf8();
                before = w;
                chars.next();
            }
            let name = &body[i + 1..end];
            if name.is_empty() || name.chars().all(|c| c.is_ascii_digit()) {
                continue;
            }
            let look =
                if c == '#' { Look { ink: Ink::Accent, back: Back::Tag, ..Look::default() } } else { ink(Ink::Accent) };
            self.look(start + i..start + end, look);
        }
    }

    /// The warning block and marker line that `dt` writes for a failed step (plan §8.4).
    fn issues(&mut self) {
        let doc = self.doc;
        for n in 0..self.lines.len() {
            let line = self.lines[n];
            let body = line.text(doc);
            let Some(attrs) = body.strip_prefix("<!-- dt:issue ").and_then(|r| r.trim_end().strip_suffix("-->")) else {
                continue;
            };
            let Some(id) = attrs.split_whitespace().find_map(|a| a.strip_prefix("id=")) else { continue };
            let mut first = n;
            while first > 0 && self.lines[first - 1].text(doc).starts_with('>') {
                first -= 1;
            }
            if first == n || !self.lines[first].text(doc).starts_with("> [!warning]") {
                continue;
            }
            let scope = self.lines[first].start..line.end;
            // The last quoted line is the terminal command; the buttons stand in its place.
            let command = self.lines[n - 1];
            let actions = if command.text(doc).starts_with("> Run `dt issues") { command.start } else { line.start };
            self.out.hides.retain(|h| !(scope.start <= h.range.start && h.range.end <= scope.end));
            for m in first..=n {
                let part = self.lines[m];
                let text = part.text(doc);
                if part.start == actions && m != n {
                    // Drawn blank rather than hidden, so the buttons have a line to stand on.
                    let range = part.start..part.end;
                    self.out.swaps.push(Swap { range, with: "\u{a0}", scope: scope.clone() });
                    continue;
                }
                let hidden = if m == first {
                    "> [!warning] ".len().min(text.len())
                } else if m == n {
                    text.len()
                } else if text.starts_with("> ") {
                    2
                } else {
                    1
                };
                if hidden > 0 {
                    let range = part.start..part.start + hidden;
                    self.out.hides.push(Hide { range, scope: scope.clone() });
                }
            }
            self.out.fills.retain(|(r, _)| !(r.start >= scope.start && r.end <= scope.end));
            self.out.fills.push((scope.clone(), FillKind::Warning));
            self.out.issues.push(IssueBlock { id: id.to_string(), scope, actions });
        }
    }
}

/// What may follow `#` in a tag, as `dt` reads it.
pub fn is_tag_char(c: char) -> bool {
    c.is_alphanumeric() || matches!(c, '_' | '/' | '-')
}

pub fn analyze(doc: &str) -> Analysis {
    let mut pass = Pass { doc, lines: lines(doc), out: Analysis::default(), literal: Vec::new() };
    pass.markdown();
    pass.blocks_by_line();
    pass.obsidian();
    pass.issues();
    pass.out
}

/// Whether the selection `sel` is on or next to `scope`.
fn touches(sel: Option<&Range<usize>>, scope: &Range<usize>) -> bool {
    sel.is_some_and(|s| s.start <= scope.end && s.end >= scope.start)
}

/// Overlapping looks, cut into runs that don't overlap.
fn flatten(looks: &[(Range<usize>, Look)]) -> Vec<(Range<usize>, Look)> {
    let mut edges: Vec<(usize, bool, usize)> = Vec::with_capacity(looks.len() * 2);
    for (i, (r, _)) in looks.iter().enumerate() {
        edges.push((r.start, true, i));
        edges.push((r.end, false, i));
    }
    edges.sort_unstable();
    let mut active: Vec<usize> = Vec::new();
    let mut out: Vec<(Range<usize>, Look)> = Vec::with_capacity(looks.len());
    let mut from = 0;
    for (at, opens, i) in edges {
        if at > from && !active.is_empty() {
            let mut look = Look::default();
            for &a in &active {
                look.merge(looks[a].1);
            }
            match out.last_mut() {
                Some(last) if last.0.end == from && last.1 == look => last.0.end = at,
                _ => out.push((from..at, look)),
            }
        }
        from = at;
        if opens {
            let n = active.partition_point(|&a| a < i);
            active.insert(n, i);
        } else {
            active.retain(|&a| a != i);
        }
    }
    out
}

/// Everything laid over the text field.
pub struct Decorations {
    pub spans: Vec<Span>,
    pub hidden: Vec<Range<usize>>,
    pub swaps: Vec<(Range<usize>, &'static str)>,
    pub strikes: Vec<(usize, usize, Option<rune::Color>)>,
    pub fills: Vec<LineFill>,
}

impl Decorations {
    pub fn apply(self, field: El) -> El {
        field
            .spans(self.spans)
            .conceal(self.hidden)
            .replace_ranges(self.swaps)
            .strikes(self.strikes)
            .line_fills(self.fills)
    }
}

impl Analysis {
    /// `selection` is `None` when the text does not have the keyboard: every marker hides.
    pub fn decorate(&self, k: &Kit, selection: Option<Range<usize>>) -> Decorations {
        let sel = selection.as_ref();
        let theme = SyntaxTheme::from_kit(k);
        let spans = flatten(&self.looks)
            .into_iter()
            .map(|(r, look)| {
                let mut span = Span::new(r.start, r.end);
                if look.bold {
                    span = span.bold();
                }
                if look.italic {
                    span = span.italic();
                }
                if look.heading != 0 {
                    let style = if look.heading == 1 { editor_text::HEADING_1 } else { editor_text::HEADING_2 };
                    span = span.size(style.size);
                } else if look.mono {
                    span = span.mono().size(editor_text::CODE.size);
                }
                match look.ink {
                    Ink::Base => {}
                    Ink::Accent => span = span.color(k.c.text_accent),
                    Ink::Muted => span = span.color(k.c.text_muted),
                    Ink::Syntax(paint) => span = span.color(theme.paint(paint)),
                }
                if look.underline {
                    span = span.underline(k.c.text_accent);
                }
                match look.back {
                    Back::None => {}
                    Back::Tag => span = span.bg(k.c.layer_02, 2.0),
                    Back::Highlight => span = span.bg(k.c.warning.bg, 1.0),
                }
                span
            })
            .collect();
        let hidden = self.hides.iter().filter(|h| !touches(sel, &h.scope)).map(|h| h.range.clone()).collect();
        let swaps = self.swaps.iter().filter(|s| !touches(sel, &s.scope)).map(|s| (s.range.clone(), s.with)).collect();
        let strikes = self.strikes.iter().map(|r| (r.start, r.end, None)).collect();
        let fills = self
            .fills
            .iter()
            .map(|(r, kind)| {
                // An empty code line still shows the block.
                let fill = LineFill::new(r.start, r.end.max(r.start + 1));
                // A quote's bar stands in the margin, so wrapped lines stay clear of it.
                let fill = if *kind == FillKind::Code { fill } else { fill.outset_x(space::MD) };
                match kind {
                    FillKind::Code => fill.bg(k.c.layer_01),
                    FillKind::Quote => fill.left_bar(2.0, k.c.text_muted),
                    FillKind::Callout => fill.bg(k.c.layer_01).left_bar(2.0, k.c.text_accent),
                    FillKind::Warning => fill.bg(k.c.warning.bg).left_bar(2.0, k.c.warning.fg),
                }
            })
            .collect();
        Decorations { spans, hidden, swaps, strikes, fills }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The text as drawn with the cursor at `caret`, or without a cursor.
    fn drawn(doc: &str, caret: Option<usize>) -> String {
        let shown = analyze(doc).decorate(&Kit::neutral(false), caret.map(|c| c..c));
        let mut out = String::new();
        let mut at = 0;
        while at < doc.len() {
            if let Some(h) = shown.hidden.iter().filter(|h| h.start <= at && at < h.end).map(|h| h.end).max() {
                at = h;
                continue;
            }
            if let Some((r, with)) = shown.swaps.iter().find(|(r, _)| r.start == at) {
                out.push_str(with);
                at = r.end;
                continue;
            }
            let c = doc[at..].chars().next().unwrap();
            out.push(c);
            at += c.len_utf8();
        }
        out
    }

    fn look_of<'a>(a: &Analysis, doc: &'a str, pick: fn(&Look) -> bool) -> Vec<&'a str> {
        flatten(&a.looks).into_iter().filter(|(_, l)| pick(l)).map(|(r, _)| &doc[r]).collect()
    }

    #[test]
    fn markers_hide_everywhere_but_the_cursor_line() {
        let doc = "## Plan\n**bold** and *it* and `code` and ~~gone~~\n[text](http://x.test/#a) <http://y.test>\n";
        assert_eq!(drawn(doc, None), "Plan\nbold and it and code and gone\ntext http://y.test\n");
        assert_eq!(drawn(doc, Some(3)), "## Plan\nbold and it and code and gone\ntext http://y.test\n");
        let second = doc.find("bold").unwrap();
        assert_eq!(drawn(doc, Some(second)), "Plan\n**bold** and *it* and `code` and ~~gone~~\ntext http://y.test\n");
    }

    #[test]
    fn crlf_draws_like_lf() {
        let doc = "## Plan\r\n- one\r\n```sh\r\nls\r\n```\r\nafter\r\n";
        assert_eq!(drawn(doc, None), "Plan\r\n• one\r\nls\r\nafter\r\n");
    }

    #[test]
    fn lists_and_checkboxes() {
        let doc = "- a\n- [ ] open\n- [x] done\n  * [X] deeper\n-not a list\n";
        assert_eq!(drawn(doc, None), "• a\n☐ open\n☑ done\n  ☑ deeper\n-not a list\n");
        let boxes = analyze(doc).checkboxes;
        assert_eq!(boxes.len(), 3);
        assert_eq!(&doc[boxes[1].marker.clone()], "- [x]");
        assert_eq!(&doc[boxes[1].mark..boxes[1].mark + 1], "x");
        // Typing after the box keeps it a box; the cursor next to it shows the Markdown.
        let end = doc.find("open").unwrap() + 4;
        assert!(drawn(doc, Some(end)).contains("☐ open"));
        let beside = doc.find("open").unwrap() - 1;
        assert!(drawn(doc, Some(beside)).contains("- [ ] open"));
    }

    #[test]
    fn fences_show_only_when_the_cursor_is_in_the_block() {
        let doc = "a\n```python\ndef f():\n    pass\n```\nb\n";
        assert_eq!(drawn(doc, None), "a\ndef f():\n    pass\nb\n");
        let inside = doc.find("pass").unwrap();
        assert_eq!(drawn(doc, Some(inside)), doc);
        let block = &analyze(doc).blocks[0];
        assert_eq!(&doc[block.code.clone()], "def f():\n    pass\n");
        assert_eq!(block.lang, "python");
        let kit = Kit::neutral(true);
        assert!(analyze(doc).decorate(&kit, None).spans.iter().any(|s| s.color.is_some()));
    }

    #[test]
    fn an_unclosed_fence_is_code_to_the_end() {
        let doc = "```\n**not bold** #no\n";
        let a = analyze(doc);
        assert_eq!(&doc[a.blocks[0].code.clone()], "**not bold** #no\n");
        assert!(look_of(&a, doc, |l| l.bold || l.back == Back::Tag).is_empty());
    }

    #[test]
    fn obsidian_syntax() {
        let doc = "[[Daily/2026/x|Yesterday]] ![[shot.png]] ==hot== %%why%%\n#flaky-tests @alex #42 a#b `#c [[d]]`\n";
        assert_eq!(drawn(doc, None), "Yesterday shot.png hot %%why%%\n#flaky-tests @alex #42 a#b #c [[d]]\n");
        let a = analyze(doc);
        assert_eq!(look_of(&a, doc, |l| l.back == Back::Tag), ["#flaky-tests"]);
        assert_eq!(look_of(&a, doc, |l| l.back == Back::Highlight), ["hot"]);
        assert_eq!(look_of(&a, doc, |l| l.ink == Ink::Muted), ["%%why%%"]);
        assert_eq!(look_of(&a, doc, |l| l.ink == Ink::Accent && !l.underline), ["#flaky-tests", "@alex"]);
    }

    #[test]
    fn quotes_callouts_and_comments() {
        let doc = "> quoted\n\n> [!note] Read me\n> body\n\n<!-- hidden -->\ntail\n";
        assert_eq!(drawn(doc, None), "quoted\n\nRead me\nbody\n\n\ntail\n");
        let kinds: Vec<FillKind> = analyze(doc).fills.iter().map(|f| f.1).collect();
        assert_eq!(kinds, [FillKind::Quote, FillKind::Callout]);
    }

    #[test]
    fn an_issue_block_leaves_a_line_for_its_buttons() {
        let doc = "## Wrap-Up\n> [!warning] Wrap-up needs attention\n> Summary was short. Cost so far: $0.0026.\n> Run `dt issues retry abc`, or `dt issues dismiss abc` to write it yourself.\n<!-- dt:issue id=abc flow=wrapup -->\n";
        assert_eq!(
            drawn(doc, None),
            "Wrap-Up\nWrap-up needs attention\nSummary was short. Cost so far: $0.0026.\n\u{a0}\n\n"
        );
        let a = analyze(doc);
        assert_eq!(a.issues.len(), 1);
        assert_eq!(a.issues[0].id, "abc");
        assert!(doc[a.issues[0].actions..].starts_with("> Run"));
        assert_eq!(a.fills.iter().map(|f| f.1).collect::<Vec<_>>(), [FillKind::Warning]);
        // With the cursor in it, the block is plain Markdown again.
        assert!(drawn(doc, Some(doc.find("Summary").unwrap())).contains("> Run `dt issues"));
    }

    #[test]
    fn headings_are_listed() {
        let doc = "# Title\n## Morning Briefing\ntext\n### Sub ###\n";
        let a = analyze(doc);
        let titles: Vec<(u8, &str)> = a.headings.iter().map(|h| (h.level, h.title.as_str())).collect();
        assert_eq!(titles, [(1, "Title"), (2, "Morning Briefing"), (3, "Sub")]);
    }

    #[test]
    fn flattened_looks_do_not_overlap() {
        let looks = [(0..10, bold()), (2..4, italic()), (3..12, mono())];
        let flat = flatten(&looks);
        assert!(flat.windows(2).all(|w| w[0].0.end <= w[1].0.start));
        assert_eq!(flat[0], (0..2, bold()));
        assert_eq!(flat.last().unwrap(), &(10..12, mono()));
    }

    #[test]
    fn odd_input_does_not_panic() {
        for doc in ["", "\n", "#", "> ", ">", "- [", "- [ ]", "[[", "]]", "==", "%%", "```", "``", "é**é**é #é"] {
            let a = analyze(doc);
            a.decorate(&Kit::neutral(false), Some(0..doc.len()));
            drawn(doc, None);
        }
    }
}
