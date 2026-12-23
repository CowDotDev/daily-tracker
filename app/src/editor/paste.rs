//! What a paste turns into (plan §11): HTML becomes Markdown, except in code blocks and
//! when you ask for plain text, and text that looks like code is offered a code block.

use htmd::HtmlToMarkdown;
use htmd::options::{BulletListMarker, Options};

use super::commands::with_eol;

#[derive(Debug, PartialEq)]
pub struct Pasted {
    pub text: String,
    /// Offer **Paste as code block**.
    pub code: bool,
}

fn markdown(html: &str) -> Option<String> {
    let options = Options {
        bullet_list_marker: BulletListMarker::Dash,
        ul_bullet_spacing: 1,
        ol_number_spacing: 1,
        ..Options::default()
    };
    let converter = HtmlToMarkdown::builder().options(options).skip_tags(vec!["head", "script", "style"]).build();
    let found = converter.convert(html).ok()?;
    let found = found.trim_matches('\n');
    (!found.trim().is_empty()).then(|| found.to_string())
}

/// A guess from the shape of the lines; a wrong one only shows a hint you can dismiss.
pub fn looks_like_code(text: &str) -> bool {
    let lines: Vec<&str> = text.lines().filter(|l| !l.trim().is_empty()).collect();
    if lines.len() < 2 || text.contains("```") {
        return false;
    }
    let code = |line: &&&str| {
        let line = line.trim_end();
        let lead = line.trim_start();
        line.ends_with(['{', '}', ';', '(', '['])
            || (line.ends_with(':')
                && (line.starts_with([' ', '\t']) || lead.starts_with("def ") || lead.starts_with("class ")))
            || [
                "def ",
                "fn ",
                "func ",
                "function ",
                "class ",
                "import ",
                "from ",
                "const ",
                "let ",
                "return",
                "pub ",
                "#include",
                "SELECT ",
                "$ ",
            ]
            .iter()
            .any(|k| lead.starts_with(k))
            || (line.starts_with("    ") && !lead.starts_with(['-', '*', '+']))
    };
    lines.iter().filter(code).count() * 2 >= lines.len()
}

/// `text` and `html` are what the clipboard holds. `plain` asks for the text as it is.
pub fn convert(text: &str, html: Option<&str>, plain: bool, eol: &str) -> Pasted {
    if plain {
        return Pasted { text: with_eol(text, eol), code: false };
    }
    // An editor's HTML is coloured spans around the code: its text is the truer copy.
    if looks_like_code(text) {
        return Pasted { text: with_eol(text, eol), code: true };
    }
    let found = html.and_then(markdown);
    Pasted { text: with_eol(found.as_deref().unwrap_or(text), eol), code: false }
}

/// The fence to put around pasted code: longer than any fence inside it.
pub fn fenced(code: &str, eol: &str) -> String {
    let mut fence = "```".to_string();
    while code.contains(&fence) {
        fence.push('`');
    }
    let code = code.trim_end_matches(['\r', '\n']);
    format!("{fence}{eol}{code}{eol}{fence}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn html_becomes_markdown() {
        let html = "<head><style>p{}</style></head><h2>Notes</h2><ul><li><b>one</b></li><li><a href=\"https://x.test\">two</a></li></ul>";
        let got = convert("Notes\none\ntwo", Some(html), false, "\n");
        assert_eq!(got.text, "## Notes\n\n- **one**\n- [two](https://x.test)");
        assert!(!got.code);
        assert_eq!(convert("Notes\none", Some(html), true, "\n").text, "Notes\none");
        assert_eq!(convert("a\nb", Some("<p>a</p><p>b</p>"), false, "\r\n").text, "a\r\n\r\nb");
    }

    #[test]
    fn code_keeps_its_text_and_is_offered_a_block() {
        let code = "def f():\n    return 1\n";
        let got = convert(code, Some("<div><span>def</span></div>"), false, "\r\n");
        assert_eq!(got, Pasted { text: "def f():\r\n    return 1\r\n".into(), code: true });
        assert!(looks_like_code("const a = 1;\nfoo(a);"));
        assert!(!looks_like_code("Finished the release notes.\nNext: rollback steps."));
        assert!(!looks_like_code("- one\n    - nested\n- two"));
        assert!(!looks_like_code("one line;"));
    }

    #[test]
    fn fences_outgrow_the_code() {
        assert_eq!(fenced("ls\n", "\n"), "```\nls\n```");
        assert_eq!(fenced("```\nx\n```", "\n"), "````\n```\nx\n```\n````");
    }
}
