//! Text direction: which stretches of a label run right to left, and the order
//! they are drawn in.
//!
//! This is the Unicode bidirectional algorithm (UAX #9) for one line of text,
//! without the control characters for explicit embedding.

use std::ops::Range;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Class {
    /// Strong: left to right, right to left, and Arabic letters.
    L,
    R,
    Al,
    /// European and Arabic digits, and what may stand between or beside them.
    En,
    An,
    Sign,
    Unit,
    Separator,
    /// Takes the class of the character before it. Embedding controls count as
    /// this too, which makes them do nothing.
    Mark,
    Neutral,
}
use Class::*;

/// Stands for a formula, which is laid out as one left-to-right letter.
pub const FORMULA: char = '\u{FFFC}';

fn class(c: char) -> Class {
    match c {
        '0'..='9' | '\u{6F0}'..='\u{6F9}' | '²' | '³' | '¹' | '⁰'..='⁹' | '₀'..='₉' => {
            En
        }
        '\u{600}'..='\u{605}' | '\u{660}'..='\u{669}' | '\u{66B}' | '\u{66C}' | '\u{6DD}' => An,
        '+' | '-' | '−' | '⁺' | '⁻' | '₊' | '₋' => Sign,
        '#' | '$' | '%' | '¢'..='¥' | '°' | '±' | '٪' | '‰'..='‴' | '\u{20A0}'..='\u{20CF}' => {
            Unit
        }
        ',' | '.' | '/' | ':' | '\u{A0}' | '\u{60C}' => Separator,
        '\u{300}'..='\u{36F}'
        | '\u{591}'..='\u{5BD}'
        | '\u{5BF}'
        | '\u{5C1}'
        | '\u{5C2}'
        | '\u{5C4}'
        | '\u{5C5}'
        | '\u{5C7}'
        | '\u{610}'..='\u{61A}'
        | '\u{64B}'..='\u{65F}'
        | '\u{670}'
        | '\u{6D6}'..='\u{6DC}'
        | '\u{6DF}'..='\u{6E4}'
        | '\u{6E7}'
        | '\u{6E8}'
        | '\u{6EA}'..='\u{6ED}'
        | '\u{200B}'..='\u{200D}'
        | '\u{202A}'..='\u{202E}'
        | '\u{2066}'..='\u{2069}'
        | '\u{20D0}'..='\u{20FF}'
        | '\u{FE00}'..='\u{FE0F}'
        | '\u{FE20}'..='\u{FE2F}' => Mark,
        '\u{590}'..='\u{5FF}'
        | '\u{7C0}'..='\u{85F}'
        | '\u{200F}'
        | '\u{FB1D}'..='\u{FB4F}'
        | '\u{10800}'..='\u{10FFF}'
        | '\u{1E800}'..='\u{1EFFF}' => R,
        '\u{600}'..='\u{7BF}'
        | '\u{860}'..='\u{8FF}'
        | '\u{FB50}'..='\u{FDFF}'
        | '\u{FE70}'..='\u{FEFE}' => Al,
        '\u{200E}' | FORMULA => L,
        _ if c.is_alphanumeric() => L,
        _ => Neutral,
    }
}

/// Whether `text` has right-to-left letters or Arabic digits, so that its order
/// on the page may differ from its order in memory.
pub fn has_rtl(text: &str) -> bool {
    // Most labels are ASCII, and none of the scripts comes before Hebrew.
    !text.is_ascii() && (text.chars()).any(|c| c >= '\u{590}' && matches!(class(c), R | Al | An))
}

/// Whether a label reads from right to left: the direction of its first letter
/// outside formulas.
pub fn starts_rtl(text: &str) -> bool {
    has_rtl(text)
        && (text.chars().filter(|c| *c != FORMULA).map(class))
            .find(|c| matches!(c, L | R | Al))
            .is_some_and(|c| c != L)
}

/// The stretches of `text` in the order they are drawn, left to right, each with
/// whether it runs right to left. `rtl` is the direction of the whole label.
pub fn visual_runs(text: &str, rtl: bool) -> Vec<(Range<usize>, bool)> {
    if !rtl && !has_rtl(text) {
        return vec![(0..text.len(), false)];
    }
    let levels = levels(text, rtl);
    let mut runs: Vec<(Range<usize>, u8)> = Vec::new();
    for ((start, c), level) in text.char_indices().zip(levels) {
        let end = start + c.len_utf8();
        match runs.last_mut() {
            Some((range, l)) if *l == level => range.end = end,
            _ => runs.push((start..end, level)),
        }
    }
    // Rule L2: reverse every stretch at or above each level, highest first.
    for level in (1..=2).rev() {
        for part in runs.chunk_by_mut(|a, b| (a.1 >= level) == (b.1 >= level)) {
            if part[0].1 >= level {
                part.reverse();
            }
        }
    }
    runs.into_iter().map(|(r, l)| (r, l % 2 == 1)).collect()
}

/// The embedding level of each character: even runs left to right, odd right to
/// left.
fn levels(text: &str, rtl: bool) -> Vec<u8> {
    let base = if rtl { R } else { L };
    let original: Vec<Class> = text.chars().map(class).collect();
    let mut cs = original.clone();
    let n = cs.len();
    // W1 to W3: marks, digits after Arabic letters, then the letters themselves.
    let (mut prev, mut strong) = (base, base);
    for c in &mut cs {
        if *c == Mark {
            *c = prev;
        }
        prev = *c;
        match *c {
            L | R | Al => strong = *c,
            En if strong == Al => *c = An,
            _ => {}
        }
    }
    cs.iter_mut().filter(|c| **c == Al).for_each(|c| *c = R);
    // W4: one separator inside a number belongs to it.
    for i in 1..n.saturating_sub(1) {
        let (a, b) = (cs[i - 1], cs[i + 1]);
        if a == b && (cs[i] == Separator && matches!(a, En | An) || cs[i] == Sign && a == En) {
            cs[i] = a;
        }
    }
    // W5 and W6: units beside a number belong to it, others are neutral.
    let mut i = 0;
    while i < n {
        let end = (i..n).find(|&j| cs[j] != cs[i]).unwrap_or(n);
        if cs[i] == Unit {
            let number = i > 0 && cs[i - 1] == En || end < n && cs[end] == En;
            cs[i..end].fill(if number { En } else { Neutral });
        }
        i = end;
    }
    for c in &mut cs {
        if matches!(c, Sign | Separator) {
            *c = Neutral;
        }
    }
    // W7: digits in left-to-right text are part of it.
    let mut strong = base;
    for c in &mut cs {
        match *c {
            L | R => strong = *c,
            En if strong == L => *c = L,
            _ => {}
        }
    }
    // Digits count as right to left from here on.
    let side = |c: Class| if c == L { L } else { R };
    // N0: a pair of brackets follows the label if anything inside does, else
    // what is inside if the text before agrees.
    for (a, b) in bracket_pairs(text) {
        let inside = |dir| (cs[a + 1..b].iter()).any(|c| *c != Neutral && side(*c) == dir);
        let other = if rtl { L } else { R };
        let before = cs[..a].iter().rev().find(|c| **c != Neutral);
        let dir = match (inside(base), inside(other)) {
            (false, false) => continue,
            (false, true) if before.is_some_and(|c| side(*c) == other) => other,
            _ => base,
        };
        (cs[a], cs[b]) = (dir, dir);
    }
    // N1 and N2: neutrals between two stretches of one direction join them, the
    // rest follow the label.
    let mut i = 0;
    while i < n {
        if cs[i] != Neutral {
            i += 1;
            continue;
        }
        let end = (i..n).find(|&j| cs[j] != Neutral).unwrap_or(n);
        let before = if i > 0 { side(cs[i - 1]) } else { base };
        let after = if end < n { side(cs[end]) } else { base };
        cs[i..end].fill(if before == after { before } else { base });
        i = end;
    }
    let mut out: Vec<u8> = (cs.iter())
        .map(|c| match c {
            R => 1,
            L if !rtl => 0,
            _ => 2,
        })
        .collect();
    // L1: spaces at the end stay at the end.
    let spaces = text.chars().rev().take_while(|c| c.is_whitespace()).count();
    out[n - spaces..].fill(rtl as u8);
    out
}

/// The character indices of matching brackets, in order of the opening one.
fn bracket_pairs(text: &str) -> Vec<(usize, usize)> {
    let mut open: Vec<(char, usize)> = Vec::new();
    let mut pairs = Vec::new();
    for (i, c) in text.chars().enumerate() {
        match c {
            '(' => open.push((')', i)),
            '[' => open.push((']', i)),
            '{' => open.push(('}', i)),
            _ => {
                if let Some(k) = open.iter().rposition(|(close, _)| *close == c) {
                    pairs.push((open[k].1, i));
                    open.truncate(k);
                }
            }
        }
    }
    pairs.sort_unstable();
    pairs
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The characters of `text` in drawing order.
    fn drawn(text: &str) -> String {
        let mut out = String::new();
        for (range, rtl) in visual_runs(text, starts_rtl(text)) {
            let part = &text[range];
            if rtl {
                out.extend(part.chars().rev());
            } else {
                out.push_str(part);
            }
        }
        out
    }

    // Expected orders follow the reference implementation's rules. Hebrew
    // letters are written as escapes so that editors do not reorder the source:
    // \u{5D0} alef, \u{5D1} bet, \u{5D2} gimel; \u{628} is Arabic beh.
    #[test]
    fn mixed_text_is_drawn_in_reading_order() {
        for (text, want) in [
            ("Time (s)", "Time (s)"),
            ("\u{5D0}\u{5D1}\u{5D2}", "\u{5D2}\u{5D1}\u{5D0}"),
            ("a \u{5D0}\u{5D1} b", "a \u{5D1}\u{5D0} b"),
            // A Hebrew label with a Latin unit: the unit goes left of the word.
            ("\u{5D0}\u{5D1} (ms)", ")ms( \u{5D1}\u{5D0}"),
            ("\u{5D0} 12.5%", "12.5% \u{5D0}"),
            ("\u{5D0} -5", "5- \u{5D0}"),
            ("x \u{5D0} 12 \u{5D1} y", "x \u{5D1} 12 \u{5D0} y"),
            ("\u{628} 12:30", "12:30 \u{628}"),
            ("a \u{5D0} ", "a \u{5D0} "),
            ("5 \u{5D0}", "\u{5D0} 5"),
            ("a (\u{5D0}\u{5D1}) 5", "a (\u{5D1}\u{5D0}) 5"),
            ("\u{5D0} (b) c", "c )b( \u{5D0}"),
        ] {
            assert_eq!(drawn(text), want, "{text:?}");
        }
    }

    #[test]
    fn the_first_letter_sets_the_direction() {
        assert!(starts_rtl("5 \u{5D0} b"));
        assert!(!starts_rtl("5 b \u{5D0}"));
        assert!(!starts_rtl("12 %"));
        assert!(!starts_rtl("\u{661}"));
    }
}
