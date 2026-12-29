//! LaTeX command tables, with each symbol's TeX atom class so layout can apply
//! the right inter-atom spacing.
//!
//! This module also decides, for every character of a span, *which face draws
//! it* — see [`place_char`].

use crate::math::{FaceStyle, FontSet};
use Class::*;

/// TeX math atom class. Determines inter-atom spacing (see `spacing.rs`).
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Class {
    Ord,
    Op,
    Bin,
    Rel,
    Open,
    Close,
    Punct,
    Inner,
}

/// A math alphabet style introduced by `\mathbf`, `\mathbb`, ... `None` means
/// the default (single letters become math-italic).
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Style {
    Default,
    Rm,
    Bf,
    It,
    BfIt,
    Bb,
    Cal,
    Frak,
    Sf,
    SfBf,
    Tt,
}

/// Every named symbol: LaTeX name, character and atom class. Characters follow
/// the unicode-math package; lowercase Greek is the *upright* codepoint, which
/// the caller maps to italic by the default convention.
#[rustfmt::skip]
pub const SYMBOLS: &[(&str, char, Class)] = &[
    // lowercase Greek
    ("alpha", 'α', Ord), ("beta", 'β', Ord), ("gamma", 'γ', Ord), ("delta", 'δ', Ord),
    ("epsilon", 'ϵ', Ord), ("varepsilon", 'ε', Ord), ("zeta", 'ζ', Ord), ("eta", 'η', Ord),
    ("theta", 'θ', Ord), ("vartheta", 'ϑ', Ord), ("iota", 'ι', Ord), ("kappa", 'κ', Ord),
    ("varkappa", 'ϰ', Ord), ("lambda", 'λ', Ord), ("mu", 'μ', Ord), ("nu", 'ν', Ord),
    ("xi", 'ξ', Ord), ("omicron", 'ο', Ord), ("pi", 'π', Ord), ("varpi", 'ϖ', Ord),
    ("rho", 'ρ', Ord), ("varrho", 'ϱ', Ord), ("sigma", 'σ', Ord), ("varsigma", 'ς', Ord),
    ("tau", 'τ', Ord), ("upsilon", 'υ', Ord), ("phi", 'ϕ', Ord), ("varphi", 'φ', Ord),
    ("chi", 'χ', Ord), ("psi", 'ψ', Ord), ("omega", 'ω', Ord),
    // uppercase Greek (upright)
    ("Alpha", 'Α', Ord), ("Beta", 'Β', Ord), ("Gamma", 'Γ', Ord), ("Delta", 'Δ', Ord),
    ("Epsilon", 'Ε', Ord), ("Zeta", 'Ζ', Ord), ("Eta", 'Η', Ord), ("Theta", 'Θ', Ord),
    ("Iota", 'Ι', Ord), ("Kappa", 'Κ', Ord), ("Lambda", 'Λ', Ord), ("Mu", 'Μ', Ord),
    ("Nu", 'Ν', Ord), ("Xi", 'Ξ', Ord), ("Omicron", 'Ο', Ord), ("Pi", 'Π', Ord),
    ("Rho", 'Ρ', Ord), ("Sigma", 'Σ', Ord), ("Tau", 'Τ', Ord), ("Upsilon", 'Υ', Ord),
    ("Phi", 'Φ', Ord), ("Chi", 'Χ', Ord), ("Psi", 'Ψ', Ord), ("Omega", 'Ω', Ord),
    // binary operators
    ("times", '×', Bin), ("cdot", '⋅', Bin), ("div", '÷', Bin), ("pm", '±', Bin),
    ("mp", '∓', Bin), ("ast", '∗', Bin), ("star", '⋆', Bin), ("bullet", '•', Bin),
    ("circ", '∘', Bin), ("bigcirc", '◯', Bin), ("oplus", '⊕', Bin), ("ominus", '⊖', Bin),
    ("otimes", '⊗', Bin), ("oslash", '⊘', Bin), ("odot", '⊙', Bin), ("boxplus", '⊞', Bin),
    ("boxtimes", '⊠', Bin), ("cup", '∪', Bin), ("cap", '∩', Bin), ("uplus", '⊎', Bin),
    ("sqcup", '⊔', Bin), ("sqcap", '⊓', Bin), ("wedge", '∧', Bin), ("land", '∧', Bin),
    ("vee", '∨', Bin), ("lor", '∨', Bin), ("setminus", '∖', Bin), ("wr", '≀', Bin),
    ("diamond", '⋄', Bin), ("bigtriangleup", '△', Bin), ("bigtriangledown", '▽', Bin),
    ("triangleleft", '◁', Bin), ("triangleright", '▷', Bin), ("ltimes", '⋉', Bin),
    ("rtimes", '⋊', Bin), ("dagger", '†', Bin), ("ddagger", '‡', Bin), ("amalg", '⨿', Bin),
    // relations
    ("leq", '≤', Rel), ("le", '≤', Rel), ("geq", '≥', Rel), ("ge", '≥', Rel),
    ("leqslant", '⩽', Rel), ("geqslant", '⩾', Rel), ("lt", '<', Rel), ("gt", '>', Rel),
    ("neq", '≠', Rel), ("ne", '≠', Rel), ("equiv", '≡', Rel), ("approx", '≈', Rel),
    ("approxeq", '≊', Rel), ("simeq", '≃', Rel), ("cong", '≅', Rel), ("asymp", '≍', Rel),
    ("ll", '≪', Rel), ("gg", '≫', Rel), ("lll", '⋘', Rel), ("ggg", '⋙', Rel),
    ("lesssim", '≲', Rel), ("gtrsim", '≳', Rel), ("lessgtr", '≶', Rel), ("gtrless", '≷', Rel),
    ("propto", '∝', Rel), ("sim", '∼', Rel), ("prec", '≺', Rel), ("succ", '≻', Rel),
    ("preceq", '⪯', Rel), ("succeq", '⪰', Rel), ("subset", '⊂', Rel), ("supset", '⊃', Rel),
    ("subseteq", '⊆', Rel), ("supseteq", '⊇', Rel), ("subsetneq", '⊊', Rel),
    ("supsetneq", '⊋', Rel), ("sqsubseteq", '⊑', Rel), ("sqsupseteq", '⊒', Rel),
    ("in", '∈', Rel), ("notin", '∉', Rel), ("ni", '∋', Rel), ("owns", '∋', Rel),
    ("perp", '⊥', Rel), ("parallel", '∥', Rel), ("mid", '∣', Rel), ("models", '⊨', Rel),
    ("vDash", '⊨', Rel), ("vdash", '⊢', Rel), ("dashv", '⊣', Rel), ("doteq", '≐', Rel),
    ("triangleq", '≜', Rel), ("coloneqq", '≔', Rel), ("bowtie", '⋈', Rel),
    ("smile", '⌣', Rel), ("frown", '⌢', Rel), ("therefore", '∴', Rel), ("because", '∵', Rel),
    ("nless", '≮', Rel), ("ngtr", '≯', Rel), ("nleq", '≰', Rel), ("ngeq", '≱', Rel),
    ("nsim", '≁', Rel), ("ncong", '≇', Rel), ("nmid", '∤', Rel), ("nparallel", '∦', Rel),
    ("nsubseteq", '⊈', Rel), ("nsupseteq", '⊉', Rel),
    // arrows (relations)
    ("rightarrow", '→', Rel), ("to", '→', Rel), ("leftarrow", '←', Rel), ("gets", '←', Rel),
    ("leftrightarrow", '↔', Rel), ("mapsto", '↦', Rel), ("Rightarrow", '⇒', Rel),
    ("Leftarrow", '⇐', Rel), ("Leftrightarrow", '⇔', Rel), ("uparrow", '↑', Rel),
    ("downarrow", '↓', Rel), ("updownarrow", '↕', Rel), ("Uparrow", '⇑', Rel),
    ("Downarrow", '⇓', Rel), ("Updownarrow", '⇕', Rel), ("nearrow", '↗', Rel),
    ("searrow", '↘', Rel), ("swarrow", '↙', Rel), ("nwarrow", '↖', Rel),
    ("hookrightarrow", '↪', Rel), ("hookleftarrow", '↩', Rel), ("longrightarrow", '⟶', Rel),
    ("longleftarrow", '⟵', Rel), ("longleftrightarrow", '⟷', Rel), ("longmapsto", '⟼', Rel),
    ("Longrightarrow", '⟹', Rel), ("implies", '⟹', Rel), ("Longleftarrow", '⟸', Rel),
    ("impliedby", '⟸', Rel), ("Longleftrightarrow", '⟺', Rel), ("iff", '⟺', Rel),
    ("rightleftharpoons", '⇌', Rel), ("leftrightharpoons", '⇋', Rel),
    ("rightleftarrows", '⇄', Rel), ("leftrightarrows", '⇆', Rel),
    ("rightharpoonup", '⇀', Rel), ("rightharpoondown", '⇁', Rel), ("leftharpoonup", '↼', Rel),
    ("leftharpoondown", '↽', Rel), ("rightsquigarrow", '⇝', Rel), ("leadsto", '⇝', Rel),
    ("twoheadrightarrow", '↠', Rel), ("circlearrowleft", '↺', Rel),
    ("circlearrowright", '↻', Rel), ("nrightarrow", '↛', Rel), ("nleftarrow", '↚', Rel),
    ("nRightarrow", '⇏', Rel),
    // big operators
    ("sum", '∑', Op), ("prod", '∏', Op), ("coprod", '∐', Op), ("int", '∫', Op),
    ("iint", '∬', Op), ("iiint", '∭', Op), ("oint", '∮', Op), ("oiint", '∯', Op),
    ("bigcup", '⋃', Op), ("bigcap", '⋂', Op), ("bigoplus", '⨁', Op), ("bigotimes", '⨂', Op),
    ("bigodot", '⨀', Op), ("bigvee", '⋁', Op), ("bigwedge", '⋀', Op), ("biguplus", '⨄', Op),
    ("bigsqcup", '⨆', Op),
    // delimiters
    ("langle", '⟨', Open), ("rangle", '⟩', Close), ("lfloor", '⌊', Open), ("rfloor", '⌋', Close),
    ("lceil", '⌈', Open), ("rceil", '⌉', Close), ("{", '{', Open), ("}", '}', Close),
    ("lbrace", '{', Open), ("rbrace", '}', Close), ("lbrack", '[', Open), ("rbrack", ']', Close),
    ("|", '‖', Ord), ("Vert", '‖', Ord), ("vert", '|', Ord), ("lVert", '‖', Open),
    ("rVert", '‖', Close), ("lvert", '|', Open), ("rvert", '|', Close), ("backslash", '\\', Ord),
    // punctuation and dots
    ("colon", ':', Punct), ("ldots", '…', Inner), ("dots", '…', Inner), ("dotsc", '…', Inner),
    ("cdots", '⋯', Inner), ("dotsb", '⋯', Inner), ("vdots", '⋮', Inner), ("ddots", '⋱', Inner),
    // characters TeX reserves
    ("%", '%', Ord), ("#", '#', Ord), ("&", '&', Ord), ("_", '_', Ord), ("$", '$', Ord),
    // units, text symbols and signs of biology
    ("AA", 'Å', Ord), ("aa", 'å', Ord), ("degree", '°', Ord), ("celsius", '℃', Ord),
    ("micro", 'µ', Ord), ("ohm", 'Ω', Ord), ("perthousand", '‰', Ord), ("mho", '℧', Ord),
    ("O", 'Ø', Ord), ("o", 'ø', Ord), ("AE", 'Æ', Ord), ("ae", 'æ', Ord), ("ss", 'ß', Ord),
    ("S", '§', Ord), ("P", '¶', Ord), ("copyright", '©', Ord), ("pounds", '£', Ord),
    ("male", '♂', Ord), ("female", '♀', Ord), ("checkmark", '✓', Ord),
    // ordinary symbols
    ("infty", '∞', Ord), ("partial", '∂', Ord), ("nabla", '∇', Ord), ("forall", '∀', Ord),
    ("exists", '∃', Ord), ("nexists", '∄', Ord), ("neg", '¬', Ord), ("lnot", '¬', Ord),
    ("emptyset", '∅', Ord), ("varnothing", '∅', Ord), ("complement", '∁', Ord),
    ("hbar", 'ℏ', Ord), ("hslash", 'ℏ', Ord), ("ell", 'ℓ', Ord), ("imath", 'ı', Ord),
    ("jmath", 'ȷ', Ord), ("Re", 'ℜ', Ord), ("Im", 'ℑ', Ord), ("aleph", 'ℵ', Ord),
    ("beth", 'ℶ', Ord), ("wp", '℘', Ord), ("angle", '∠', Ord), ("measuredangle", '∡', Ord),
    ("sphericalangle", '∢', Ord), ("prime", '′', Ord), ("surd", '√', Ord), ("top", '⊤', Ord),
    ("bot", '⊥', Ord), ("flat", '♭', Ord), ("natural", '♮', Ord), ("sharp", '♯', Ord),
    ("clubsuit", '♣', Ord), ("diamondsuit", '♢', Ord), ("heartsuit", '♡', Ord),
    ("spadesuit", '♠', Ord), ("Box", '□', Ord), ("square", '□', Ord), ("blacksquare", '■', Ord),
    ("triangle", '△', Ord), ("blacktriangle", '▲', Ord), ("blacktriangledown", '▼', Ord),
    ("lozenge", '◊', Ord), ("bigstar", '★', Ord),
];

/// Map a LaTeX `\name` to its Unicode character and atom class.
pub fn symbol(name: &str) -> Option<(char, Class)> {
    let (_, ch, class) = SYMBOLS.iter().find(|(n, ..)| *n == name)?;
    Some((*ch, *class))
}

/// The character `\not` makes of a relation, where Unicode has one.
#[rustfmt::skip]
pub fn negated(c: char) -> Option<char> {
    const PAIRS: &[(char, char)] = &[
        ('=', '≠'), ('<', '≮'), ('>', '≯'), ('≤', '≰'), ('≥', '≱'), ('≡', '≢'), ('≈', '≉'),
        ('∼', '≁'), ('≃', '≄'), ('≅', '≇'), ('∈', '∉'), ('∋', '∌'), ('⊂', '⊄'), ('⊃', '⊅'),
        ('⊆', '⊈'), ('⊇', '⊉'), ('≺', '⊀'), ('≻', '⊁'), ('∣', '∤'), ('|', '∤'), ('∥', '∦'),
        ('∃', '∄'), ('⊢', '⊬'), ('⊨', '⊭'), ('→', '↛'), ('←', '↚'), ('↔', '↮'), ('⇒', '⇏'),
        ('⇐', '⇍'), ('⇔', '⇎'),
    ];
    PAIRS.iter().find(|(a, _)| *a == c).map(|(_, b)| *b)
}

/// Spacing command (`\,` `\:` `\;` `\!` `\quad` `\qquad`, literal space, ...) →
/// width as a fraction of the font size (em). Negative for `\!`.
pub fn space_em(name: &str) -> Option<f32> {
    Some(match name {
        "," | "thinspace" => 0.16667,
        ":" | ">" | "medspace" => 0.22222,
        ";" | "thickspace" => 0.27778,
        "!" | "negthinspace" => -0.16667,
        " " => 0.25,
        "enspace" => 0.5,
        "quad" => 1.0,
        "qquad" => 2.0,
        _ => return None,
    })
}

/// Function names that render upright (and behave as `\mathop`): `\sin`, ...
pub fn is_function_name(name: &str) -> bool {
    matches!(
        name,
        "sin"
            | "cos"
            | "tan"
            | "cot"
            | "sec"
            | "csc"
            | "sinh"
            | "cosh"
            | "tanh"
            | "coth"
            | "log"
            | "ln"
            | "lg"
            | "exp"
            | "lim"
            | "limsup"
            | "liminf"
            | "max"
            | "min"
            | "sup"
            | "inf"
            | "det"
            | "gcd"
            | "deg"
            | "dim"
            | "hom"
            | "ker"
            | "arg"
            | "Pr"
            | "arcsin"
            | "arccos"
            | "arctan"
            | "argmax"
            | "argmin"
    )
}

/// Whether an operator's scripts go above and below it in display style, as in
/// `\max_x`; `\sin^2` keeps them at the side.
pub fn takes_limits(name: &str) -> bool {
    matches!(
        name,
        "lim"
            | "limsup"
            | "liminf"
            | "max"
            | "min"
            | "sup"
            | "inf"
            | "det"
            | "gcd"
            | "Pr"
            | "argmax"
            | "argmin"
    )
}

/// Accent command → (kind, stretches-to-width). Drawn as small vector marks.
pub fn accent(name: &str) -> Option<(&'static str, bool)> {
    let wide = matches!(
        name,
        "bar" | "overline" | "vec" | "overrightarrow" | "widehat" | "widetilde"
    );
    let kind = match name {
        "hat" | "widehat" => "hat",
        "check" => "check",
        "tilde" | "widetilde" => "tilde",
        "acute" => "acute",
        "grave" => "grave",
        "dot" => "dot",
        "ddot" => "ddot",
        "dddot" => "dddot",
        "mathring" => "ring",
        "breve" => "breve",
        "bar" | "overline" => "bar",
        "vec" | "overrightarrow" => "vec",
        _ => return None,
    };
    Some((kind, wide))
}

/// The delimiter a command names after `\left`, `\right` or `\big`.
pub fn delimiter(name: &str) -> Option<char> {
    let (ch, class) = symbol(name)?;
    let fence = matches!(class, Class::Open | Class::Close)
        || matches!(ch, '|' | '‖' | '\\' | '↑' | '↓' | '↕' | '⇑' | '⇓' | '⇕');
    fence.then_some(ch)
}

/// `\big`, `\Bigl`, `\biggr`, ... → the delimiter's height in em, and its class.
pub fn big_delimiter(name: &str) -> Option<(f32, Class)> {
    let (base, class) = match name.strip_suffix(['l', 'r', 'm']) {
        Some(base) if name.ends_with('l') => (base, Class::Open),
        Some(base) if name.ends_with('r') => (base, Class::Close),
        Some(base) => (base, Class::Rel),
        None => (name, Class::Ord),
    };
    let em = match base {
        "big" => 1.2,
        "Big" => 1.8,
        "bigg" => 2.4,
        "Bigg" => 3.0,
        _ => return None,
    };
    Some((em, class))
}

/// Commands of the physics package that fence their argument.
pub fn fences(name: &str) -> Option<(char, char)> {
    Some(match name {
        "abs" => ('|', '|'),
        "norm" => ('‖', '‖'),
        "bra" => ('⟨', '|'),
        "ket" => ('|', '⟩'),
        "braket" => ('⟨', '⟩'),
        _ => return None,
    })
}

/// Map a Latin or Greek letter to its Mathematical-Italic codepoint, matching
/// the matplotlib/LaTeX default (variables look like italic math). Digits,
/// operators, punctuation and uppercase Greek pass through upright.
pub fn math_italic(c: char) -> char {
    let o = c as u32;
    match o {
        0x41..=0x5A => char::from_u32(0x1D434 + (o - 0x41)).unwrap(), // A-Z
        0x68 => 'ℎ',                                                  // italic h (U+210E)
        0x61..=0x7A => char::from_u32(0x1D44E + (o - 0x61)).unwrap(), // a-z
        0x391..=0x3A9 => c,
        _ => greek(c, 0x1D6E2),
    }
}

/// `c` in the Greek alphabet that starts at `base`: Unicode repeats the same 58
/// letters per style, capitals first. Other characters pass through.
fn greek(c: char, base: u32) -> char {
    let i = match c {
        'Α'..='Ω' => c as u32 - 0x391,
        'α'..='ω' => c as u32 - 0x3B1 + 26,
        'ϵ' => 52,
        'ϑ' => 53,
        'ϰ' => 54,
        'ϕ' => 55,
        'ϱ' => 56,
        'ϖ' => 57,
        _ => return c,
    };
    char::from_u32(base + i).unwrap()
}

// Letterlike-block "holes" in the Mathematical Alphanumeric Symbols ranges.
fn bb_exc(c: char) -> Option<char> {
    Some(match c {
        'C' => 'ℂ',
        'H' => 'ℍ',
        'N' => 'ℕ',
        'P' => 'ℙ',
        'Q' => 'ℚ',
        'R' => 'ℝ',
        'Z' => 'ℤ',
        _ => return None,
    })
}
fn script_exc(c: char) -> Option<char> {
    Some(match c {
        'B' => 'ℬ',
        'E' => 'ℰ',
        'F' => 'ℱ',
        'H' => 'ℋ',
        'I' => 'ℐ',
        'L' => 'ℒ',
        'M' => 'ℳ',
        'R' => 'ℛ',
        'e' => 'ℯ',
        'g' => 'ℊ',
        'o' => 'ℴ',
        _ => return None,
    })
}
fn fraktur_exc(c: char) -> Option<char> {
    Some(match c {
        'C' => 'ℭ',
        'H' => 'ℌ',
        'I' => 'ℑ',
        'R' => 'ℜ',
        'Z' => 'ℨ',
        _ => return None,
    })
}

/// A math alphabet's mapping: the Unicode base codepoints for uppercase,
/// lowercase and digits (0 when the style has no digit block), plus a lookup for
/// the characters Unicode placed outside the contiguous block (the "holes" in
/// e.g. Script and Fraktur).
type AlphabetMap = (u32, u32, u32, fn(char) -> Option<char>);

/// Map one character to its codepoint under the active math alphabet style.
pub fn styled_char(c: char, style: Style) -> char {
    let (up, lo, dig, exc): AlphabetMap = match style {
        Style::Default => return math_italic(c),
        Style::It if matches!(c, 'Α'..='Ω') => return greek(c, 0x1D6E2),
        Style::It => return math_italic(c),
        Style::Rm => return c,
        Style::Bf => (0x1D400, 0x1D41A, 0x1D7CE, |_| None),
        Style::BfIt => (0x1D468, 0x1D482, 0x1D7CE, |_| None),
        Style::Bb => (0x1D538, 0x1D552, 0x1D7D8, bb_exc),
        Style::Cal => (0x1D49C, 0x1D4B6, 0, script_exc),
        Style::Frak => (0x1D504, 0x1D51E, 0, fraktur_exc),
        Style::Sf => (0x1D5A0, 0x1D5BA, 0x1D7E2, |_| None),
        Style::SfBf => (0x1D5D4, 0x1D5EE, 0x1D7EC, |_| None),
        Style::Tt => (0x1D670, 0x1D68A, 0x1D7F6, |_| None),
    };
    if let Some(e) = exc(c) {
        return e;
    }
    let o = c as u32;
    match o {
        0x41..=0x5A => char::from_u32(up + (o - 0x41)).unwrap(),
        0x61..=0x7A => char::from_u32(lo + (o - 0x61)).unwrap(),
        0x30..=0x39 if dig != 0 => char::from_u32(dig + (o - 0x30)).unwrap(),
        // Capitals stay upright in bold italic, as they do in the default.
        _ => match style {
            Style::BfIt if !matches!(c, 'Α'..='Ω') => greek(c, 0x1D71C),
            Style::Bf | Style::BfIt => greek(c, 0x1D6A8),
            Style::SfBf => greek(c, 0x1D756),
            _ => c,
        },
    }
}

/// Math alphabet command (`\mathbf`, ...) → style. `\operatorname` maps to Rm.
pub fn alphabet_style(name: &str) -> Option<Style> {
    Some(match name {
        "mathrm" | "operatorname" => Style::Rm,
        "mathnormal" => Style::Default,
        "mathbf" => Style::Bf,
        "mathit" => Style::It,
        "mathbfit" | "boldsymbol" | "bm" | "pmb" => Style::BfIt,
        "mathbb" => Style::Bb,
        "mathcal" | "mathscr" => Style::Cal,
        "mathfrak" => Style::Frak,
        "mathsf" => Style::Sf,
        "mathsfbf" | "mathbfsf" => Style::SfBf,
        "mathtt" => Style::Tt,
        _ => return None,
    })
}

/// The old font switches, which hold to the end of their group: `{\rm d}x`.
pub fn style_switch(name: &str) -> Option<Style> {
    Some(match name {
        "rm" => Style::Rm,
        "bf" => Style::Bf,
        "it" => Style::It,
        "cal" => Style::Cal,
        "sf" => Style::Sf,
        "tt" => Style::Tt,
        _ => return None,
    })
}

/// The face of a `\text`-like command inside a label set in `ambient`.
pub fn text_face(name: &str, ambient: FaceStyle) -> Option<FaceStyle> {
    let face = |bold, italic| Some(FaceStyle { bold, italic });
    match name {
        "text" | "textrm" | "textnormal" | "textup" | "mbox" | "hbox" => Some(ambient),
        "textbf" => face(true, ambient.italic),
        "textit" | "emph" => face(ambient.bold, true),
        _ => None,
    }
}

/// The substitution every literal math character gets before anything else:
/// ASCII `-` is a real minus sign, `*` a real asterisk operator. Both are
/// typographic, not stylistic, so they happen whatever face ends up drawing.
pub fn literal_char(c: char) -> char {
    match c {
        '-' => '−', // U+2212 MINUS SIGN
        '*' => '∗', // U+2217 ASTERISK OPERATOR
        _ => c,
    }
}

/// Which face draws a character, and as which codepoint: the body face uses
/// the plain letter (in its italic), the math font the Mathematical Italic one.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Placement {
    /// Draw `ch` from the body face `face`. The caller must check that the face
    /// actually has the glyph and fall back to [`Placement::Math`] if not.
    Body { ch: char, face: FaceStyle },
    /// Draw `ch` from a math face. `symbol` marks standalone signs (operators,
    /// arrows), which the sans symbol face may draw first; math-alphabet letters
    /// come only from the math font.
    Math { ch: char, symbol: bool },
}

/// Whether `c` is a letter that stands for a variable - Latin or Greek. These
/// are the characters whose *shape* a reader reads as belonging to the
/// surrounding text, which is why they follow the body family when it has them.
fn is_variable_letter(c: char) -> bool {
    matches!(c,
        'A'..='Z' | 'a'..='z'
            | '\u{0391}'..='\u{03A9}'   // Α-Ω
            | '\u{03B1}'..='\u{03C9}'   // α-ω
            | '\u{03D1}' | '\u{03D5}' | '\u{03D6}'  // ϑ ϕ ϖ
            | '\u{03F0}' | '\u{03F1}' | '\u{03F5}'  // ϰ ϱ ϵ
    )
}

/// Non-letter atoms the body face may draw, so math digits and common
/// operators match the surrounding sans labels. Big operators, radicals and
/// fences are excluded because only the math font can stretch them. Anything
/// else falls to the symbol face. Coverage is checked before use.
#[rustfmt::skip]
fn body_face_symbol(c: char) -> bool {
    matches!(c,
        '0'..='9'
            | '.' | ',' | ':' | ';' | '!' | '?' | '\'' | '\\'
            | '#' | '$' | '&' | '@' | '_' | '§' | '¶' | '©' | '£' | '€' | '‰'
            | '+' | '−' | '±' | '×' | '·' | '÷' | '/' | '%' | '¬'
            | '=' | '<' | '>' | '≤' | '≥' | '≠' | '≈' | '≡'
            | '(' | ')' | '[' | ']' | '{' | '}' | '|'
            | '∂' | '∞' | '°' | '′' | '″' | '…' | '•'
            | '¹' | '²' | '³' | 'µ' | 'ª' | 'º' | 'À'..='Ö' | 'Ø'..='ö' | 'ø'..='ɏ' // letters with accents
            | '→' | '←' | '↔'
    )
}

/// The body face a span sets `style` in, given its ambient face - or `None`
/// when the style names an alphabet only the math font has (blackboard, script,
/// Fraktur, monospace, and the Unicode sans blocks that stay stable regardless
/// of what the body family happens to be).
fn body_face_for_style(style: Style, ambient: FaceStyle) -> Option<FaceStyle> {
    Some(match style {
        // Variables lean; the weight is whatever the label around them is, so a
        // bold title's math comes out bold instead of half-bold.
        Style::Default | Style::It => FaceStyle {
            bold: ambient.bold,
            italic: true,
        },
        Style::Rm => ambient,
        Style::Bf => FaceStyle {
            bold: true,
            italic: false,
        },
        Style::BfIt => FaceStyle {
            bold: true,
            italic: true,
        },
        Style::Bb | Style::Cal | Style::Frak | Style::Sf | Style::SfBf | Style::Tt => return None,
    })
}

/// Decide the codepoint and face for `c` under alphabet `style`.
///
/// Under [`FontSet::Sans`] the body family draws whatever it can - letters,
/// Greek, digits, and the operators of [`body_face_symbol`] - and the math font
/// supplies the rest. Under [`FontSet::Stix`] every atom comes from the math
/// font, so a span is uniformly serif.
pub fn place_char(c: char, style: Style, ambient: FaceStyle, fontset: FontSet) -> Placement {
    if fontset == FontSet::Stix {
        // Uniformly serif: the sans symbol face is not consulted either.
        return Placement::Math {
            ch: styled_char(c, style),
            symbol: false,
        };
    }
    // A mark is a *symbol* when no alphabet claims it: the styling left it
    // alone and it is not a letter. `∇` and `⇒` qualify; `x`, `α` and the
    // `\mathbb{R}` that `styled_char` turned into `ℝ` do not.
    let math = || Placement::Math {
        ch: styled_char(c, style),
        symbol: styled_char(c, style) == c && !is_variable_letter(c),
    };
    let Some(face) = body_face_for_style(style, ambient) else {
        return math();
    };
    if is_variable_letter(c) {
        // Uppercase Greek is upright in the default alphabet (TeX sets `\Gamma`
        // roman and `\gamma` italic), also when `\boldsymbol` thickens it.
        let capital = matches!(c, 'Α'..='Ω');
        let face = if matches!(style, Style::Default | Style::BfIt) && capital {
            FaceStyle {
                bold: face.bold,
                italic: false,
            }
        } else {
            face
        };
        return Placement::Body { ch: c, face };
    }
    if body_face_symbol(c) {
        // Digits and operators are upright under every alphabet; only the weight
        // carries over, so `\mathbf{2}` is a bold 2 and `x_2` an ordinary one.
        return Placement::Body {
            ch: c,
            face: FaceStyle {
                bold: face.bold,
                italic: false,
            },
        };
    }
    math()
}

/// Default class for a literal (non-command) character. A symbol typed as itself
/// (`≤`, `→`) behaves like its command.
pub fn char_class(c: char) -> Class {
    match c {
        '+' | '-' | '*' | '−' | '·' => Class::Bin,
        '=' | '<' | '>' => Class::Rel,
        '(' | '[' => Class::Open,
        ')' | ']' | '!' => Class::Close,
        ',' | ';' => Class::Punct,
        _ if c.is_ascii() => Class::Ord,
        _ => (SYMBOLS.iter().find(|(_, ch, _)| *ch == c)).map_or(Class::Ord, |(.., class)| *class),
    }
}
