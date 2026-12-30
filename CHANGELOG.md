# Changelog

All notable changes to skillpack are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.63.0] - 2026-12-30

### Added

- `skillpack kbd PATH [--strict] [--json] [-o FILE]`
  inventories Markdown `<kbd>` keyboard keys in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the shortcut tags in the prose —
  `<kbd>Ctrl</kbd>+<kbd>C</kbd>` — where one missing
  `</kbd>` leaves the rest of the paragraph styled as a
  key. Each span is listed with its line range, column,
  opening tag as written, kind (plain or attributed),
  attributes, and text; a span may wrap across a line
  break inside its paragraph, and markup inside a span
  contributes its plain text. Tag names are
  case-insensitive, as in HTML (`<KBD>`, `<Kbd>` count),
  and well-formed attributes are allowed by stated rule
  and recorded (`<kbd class="key">`). Defects are issues
  with line numbers: an unbalanced tag (`<kbd>Ctrl` with
  no close, or a stray `</kbd>`), an empty span
  (`<kbd></kbd>`, `<kbd> </kbd>`), a span crossing a
  blank line, a `<kbd>` nested inside another `<kbd>`
  (one key per span keeps shortcuts portable), content
  over 32 characters of plain text (a key name, not a
  sentence), and malformed tags (self-closing `<kbd/>`,
  a spaced `< kbd>` or `</ kbd>`, ill-formed attributes
  such as `<kbd class=>`, attributes on a closing tag,
  and a tag that never ends with `>`). Frontmatter,
  fenced code blocks, inline code, HTML comments, other
  HTML tags and their attributes, link destinations and
  other URLs, and backslash-escaped tags (`\<kbd>`) are
  skipped, while a comment shown as inline code stays
  text and code inside a span stays part of its text.
  Symlinks are never followed and caches are excluded; a
  file that is not valid UTF-8 is an error on that file
  only, while a missing path, non-Markdown file,
  symlinked `PATH`, or library with no skill folders
  fails the command. Without `-o` nothing is written;
  `-o FILE` writes the text (or `--json`) report
  atomically (temporary file then rename, existing
  permissions kept, parent folders created) with a
  one-line summary, refusing a symlinked destination and
  refusing to overwrite any scanned source file. Exit
  codes mirror the sibling commands: 0 normally, 1 on a
  read error or bad `PATH`, and `--strict` exits 1 on
  any issue for CI. `--json` emits
  `{path, kind, summary, files}`: per-file spans (source,
  line/end line, column, marker, kind, attributes, text,
  words, empty flag) and issues, the summary counting
  files, spans, plain, attributed, empty, unbalanced,
  blank-line spans, nested, overlong, malformed, files
  without kbd spans, files with issues, issues, and
  errors. Library API: `build_kbd`, `check_kbd`,
  `render_kbd`, `write_kbd`, `KBD_KINDS`,
  `KBD_MAX_TEXT_LENGTH`, and the `KbdSpan`/`KbdIssue`/
  `KbdFile`/`KbdReport` types.

## [0.62.0] - 2026-12-30

### Added

- `skillpack subscripts PATH [--strict] [--json] [-o FILE]`
  inventories Markdown subscripts in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the lowered text in the prose —
  `H~2~O`, `CO~2~` — where one missing tilde leaves the
  marker standing as literal text or pairs with a later
  `~` and lowers half the paragraph. Each span is listed
  with its line range, column, marker, kind (single or
  longer), and text; nesting works as renderers treat it
  (`~outer ~inner~ outer~` is two spans), lowered text may
  sit inside a word (`H~2~O`), and a span may wrap across
  a line break inside its paragraph. Defects are issues
  with line numbers: an unbalanced marker (`H~2` with no
  close, or a stray `2~`), an empty span (`~ ~`, or a
  `~~~` standing alone), a span crossing a blank line,
  markers with a space against the text (`~ 2~`, `~2 ~`,
  `~ 2 ~` — strict renderers leave those tildes
  standing), and a marker run longer than one tilde
  (`~~~2~~~`). Exactly `~~` is strikethrough, paired or
  lone, and is never counted here — `strikethrough`
  checks that text — while a run of three or more tildes
  is claimed as an overlong subscript marker. Ordinary
  single tildes stay clean by stated rules: an unpaired
  approximation at a word boundary (`~5`, `about ~50%`,
  `~ 5`, and two of them on one line as in `~5 to ~10`
  or `~ 5 to ~ 10`), a range (`5~10`), a home path
  (`~/bin`, `~user`, `~user/bin`), and a lone spaced
  tilde (`a ~ b`) are not subscripts missing a close —
  while a spaced pair around one token (`~ 2 ~`) is still
  a spaced subscript, because approximations need no
  closing marker. Frontmatter, fenced code blocks (`~~~`
  fences included), inline code, HTML comments and tags,
  link destinations and other URLs, and backslash-escaped
  tildes (`\~not lowered\~`) are skipped, while a
  comment shown as inline code stays text and an escaped
  space or tilde inside a span is kept as text. Symlinks
  are never followed and caches are excluded; a file that
  is not valid UTF-8 is an error on that file only, while
  a missing path, non-Markdown file, symlinked `PATH`, or
  library with no skill folders fails the command. Without
  `-o` nothing is written; `-o FILE` writes the text (or
  `--json`) report atomically (temporary file then rename,
  existing permissions kept, parent folders created) with
  a one-line summary, refusing a symlinked destination and
  refusing to overwrite any scanned source file. Exit
  codes mirror the sibling commands: 0 normally, 1 on a
  read error or bad `PATH`, and `--strict` exits 1 on any
  issue for CI. `--json` emits
  `{path, kind, summary, files}`: per-file spans (source,
  line/end line, column, marker, kind, text, words, empty
  flag) and issues, the summary counting files, spans,
  single, longer, empty, unbalanced, blank-line spans,
  spaced, overlong markers, files without subscripts,
  files with issues, issues, and errors. Library API:
  `build_subscripts`, `check_subscripts`,
  `render_subscripts`, `write_subscripts`,
  `SUBSCRIPT_KINDS`, and the `SubscriptSpan`/
  `SubscriptIssue`/`SubscriptsFile`/`SubscriptsReport`
  types.

## [0.61.0] - 2026-12-30

### Added

- `skillpack superscripts PATH [--strict] [--json] [-o FILE]`
  inventories Markdown superscripts in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the raised text in the prose —
  `x^2^`, `10^th^` — where one missing caret leaves the
  marker standing as literal text or pairs with a later
  `^` and raises half the paragraph. Each span is listed
  with its line range, column, marker, kind (single or
  longer), and text; nesting works as renderers treat it
  (`^outer ^inner^ outer^` is two spans), raised text may
  sit inside a word (`un^marked^done`), and a span may
  wrap across a line break inside its paragraph. Defects
  are issues with line numbers: an unbalanced marker
  (`^2` with no close, or a stray `2^`), an empty span
  (`^^` standing alone, or `^ ^`), a span crossing a
  blank line, markers with a space against the text
  (`^ 2^`, `^2 ^`, `^ 2 ^` — strict renderers leave those
  carets standing), and a marker run longer than one
  caret (`^^2^^`; `^^` standing alone is an empty span).
  Ordinary carets stay clean by stated rules: an unpaired
  caret with spaces on both sides is an operator or a
  pointer (`a ^ b`, a lone `^` under a diagram), a caret
  between two digits is exponent notation (`2^10`), and a
  footnote label (`[^1]`, `[^1]:`) is footnote syntax —
  while a spaced pair on one line (`^ 2 ^`) is still a
  spaced superscript, because operators need no closing
  marker. Frontmatter, fenced code blocks, inline code,
  HTML comments and tags, link destinations and other
  URLs, and backslash-escaped carets (`\^not raised\^`)
  are skipped, while a comment shown as inline code stays
  text and an escaped space or caret inside a span is
  kept as text. Symlinks are never followed and caches
  are excluded; a file that is not valid UTF-8 is an
  error on that file only, while a missing path,
  non-Markdown file, symlinked `PATH`, or library with no
  skill folders fails the command. Without `-o` nothing
  is written; `-o FILE` writes the text (or `--json`)
  report atomically (temporary file then rename, existing
  permissions kept, parent folders created) with a
  one-line summary, refusing a symlinked destination and
  refusing to overwrite any scanned source file. Exit
  codes mirror the sibling commands: 0 normally, 1 on a
  read error or bad `PATH`, and `--strict` exits 1 on
  any issue for CI. `--json` emits
  `{path, kind, summary, files}`: per-file spans (source,
  line/end line, column, marker, kind, text, words, empty
  flag) and issues, the summary counting files, spans,
  single, longer, empty, unbalanced, blank-line spans,
  spaced, overlong markers, files without superscripts,
  files with issues, issues, and errors. Library API:
  `build_superscripts`, `check_superscripts`,
  `render_superscripts`, `write_superscripts`,
  `SUPERSCRIPT_KINDS`, and the `SuperscriptSpan`/
  `SuperscriptIssue`/`SuperscriptsFile`/
  `SuperscriptsReport` types.

## [0.60.0] - 2026-12-29

### Added

- `skillpack highlights PATH [--strict] [--json] [-o FILE]`
  inventories Markdown highlights in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the marked text in the prose —
  `==key point==` — where one missing equals sign leaves
  the markers standing as literal text or pairs with a
  later `==` and highlights half the paragraph. Each span
  is listed with its line range, column, marker, kind
  (double or longer), and text; nesting works as renderers
  treat it (`==outer ==inner== outer==` is two spans),
  highlighted text may sit inside a word
  (`un==marked==done`), and a span may wrap across a line
  break inside its paragraph. Defects are issues with line
  numbers: an unbalanced marker (`==key point` with no
  close, or a stray `key point==`), an empty span (`====`
  standing alone, or `== ==`), a span crossing a blank
  line, markers with a space against the text (`== key==`,
  `==key ==`, `== key ==` — strict renderers leave those
  equals signs standing), and a marker run longer than
  `==` (`===key===`; `====` standing alone is an empty
  span). A single `=` is always left alone: an assignment
  or comparison (`x = 1`, `a = b`), a setext heading
  underline (a line of nothing but equals signs under a
  title), and any other lone equals sign never pair up.
  Ordinary double equals stay clean too, by a stated rule:
  an unpaired `==` with spaces on both sides and a word
  before it on the line is a comparison (`a == b`, and the
  strict `a === b`), not a highlight missing its close,
  and an operator spelling such as `!==`, `<==`, or `==>`
  is code, not markup — while a spaced pair (`== key ==`)
  is still a spaced highlight, because comparisons need no
  closing marker. Frontmatter, fenced code blocks, inline
  code, HTML comments, link destinations and other URLs,
  and backslash-escaped equals signs (`\==not marked\==`)
  are skipped, while a comment shown as inline code stays
  text. Symlinks are never followed and caches are
  excluded; a file that is not valid UTF-8 is an error on
  that file only, while a missing path, non-Markdown file,
  symlinked `PATH`, or library with no skill folders fails
  the command. Without `-o` nothing is written; `-o FILE`
  writes the text (or `--json`) report atomically
  (temporary file then rename, existing permissions kept,
  parent folders created) with a one-line summary, refusing
  a symlinked destination and refusing to overwrite any
  scanned source file. Exit codes mirror the sibling
  commands: 0 normally, 1 on a read error or bad `PATH`, and
  `--strict` exits 1 on any issue for CI. `--json` emits
  `{path, kind, summary, files}`: per-file spans (source,
  line/end line, column, marker, kind, text, words, empty
  flag) and issues, the summary counting files, spans,
  double, longer, empty, unbalanced, blank-line spans,
  spaced, overlong markers, files without highlights,
  files with issues, issues, and errors. Library API:
  `build_highlights`, `check_highlights`,
  `render_highlights`, `write_highlights`,
  `HIGHLIGHT_KINDS`, and the `HighlightSpan`/
  `HighlightIssue`/`HighlightsFile`/`HighlightsReport`
  types.

## [0.59.0] - 2026-12-29

### Added

- `skillpack math PATH [--strict] [--json] [-o FILE]`
  inventories Markdown math in a single `.md`/`.markdown`
  file, one skill folder, or a library directory and
  checks the formulas in the prose — inline `$x + y$` and
  display `$$x^2$$` — where one missing dollar turns the
  rest of a paragraph into an equation or leaves the
  dollars standing as literal text. Each span is listed
  with its line range, column, delimiter, kind (inline,
  display, or longer), and text; inline math may wrap
  across a line break inside its paragraph and display
  math may run over many lines, blank lines included.
  Defects are issues with line numbers: an unbalanced
  delimiter (`$$x + y` with no closing `$$`, `$x + y` with
  no closing `$`, or a stray `x + y$`), an empty span
  (`$$$$`, `$$ $$`, `$ $`), an inline span crossing a
  blank line, spaces just inside inline delimiters
  (`$ x + y$`, `$x + y $`, `$ x + y $` — strict renderers
  leave those dollars standing, while display math may be
  padded), and a delimiter run longer than `$$`
  (`$$$x$$$`; `$$$$` standing alone is an empty display
  span). Plain currency stays clean, by a stated rule: a
  closing `$` immediately followed by a digit never closes
  inline math, so `$5 and $10`, `$5-$10`, and `from $5 to
  $10` are amounts; a lone amount (`$5`, `$5.00`, `$1,000`,
  `$5k`, `$5 million`) is money; and a digit-led dollar
  whose would-be span is an amount followed by prose
  (`$5 and $x$`) is money while the second pair is math.
  A tight digit-led span is a formula, because currency
  needs no closing dollar: `$5$`, `$2x + 1$`, and `$3.14$`
  are math, and a spaced digit-led expression (`$ 2 + 2 $`)
  is spaced math. Variable mentions (`$HOME and $PATH`,
  `$name and $other`, `$HOME/bin`), a lone `$` sign in
  prose, and an amount with the sign after it (`5$`) are
  not math. Frontmatter, fenced code blocks, inline code,
  HTML comments, link destinations and other URLs, and
  backslash-escaped dollars (`\$5`, and `\$` inside a
  formula) are skipped, while a comment shown as inline
  code stays text. Symlinks are never followed and caches
  are excluded; a file that is not valid UTF-8 is an error
  on that file only, while a missing path, non-Markdown
  file, symlinked `PATH`, or library with no skill folders
  fails the command. Without `-o` nothing is written;
  `-o FILE` writes the text (or `--json`) report atomically
  (temporary file then rename, existing permissions kept,
  parent folders created) with a one-line summary, refusing
  a symlinked destination and refusing to overwrite any
  scanned source file. Exit codes mirror the sibling
  commands: 0 normally, 1 on a read error or bad `PATH`, and
  `--strict` exits 1 on any issue for CI. `--json` emits
  `{path, kind, summary, files}`: per-file spans (source,
  line/end line, column, delimiter, kind, text, chars,
  empty flag) and issues, the summary counting files,
  spans, inline, display, longer, empty, unbalanced,
  blank-line spans, spaced, overlong delimiters, files
  without math, files with issues, issues, and errors.
  Library API: `build_math`, `check_math`, `render_math`,
  `write_math`, `MATH_KINDS`, and the `MathSpan`/
  `MathIssue`/`MathFile`/`MathReport` types.

## [0.58.0] - 2026-12-29

### Added

- `skillpack autolinks PATH [--strict] [--json] [-o FILE]`
  inventories Markdown autolinks in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the one link spelling a writer types
  from memory — `<https://…>`, `<name@example.com>` —
  where one slip leaves literal angle brackets standing
  for every reader, while a bare `https://…` or
  `name@example.com` in prose only becomes a link in some
  renderers. Each entry is listed with its line, column,
  text as written, kind (uri, email, bare-url, bare-email,
  or empty), target, and whether it is a well-formed
  spelling. Defects are issues with line numbers: an empty
  pair of brackets (`<>`), a malformed angle autolink (a
  missing scheme `<example.com>` or `<www.example.com>`, a
  space inside `<https://example.com/a b>`, a missing
  closing bracket `<https://example.com`, a scheme with
  no address after it `<https:>`, `<https://>`), an
  invalid email autolink (`<name@example>` with no dot in
  the domain, `<name@>`, `<@example.com>`,
  `<na..me@example.com>`, `<name@-example.com>`, a space
  around the `@`, `<mailto:not-an-email>`), a bare URL in
  prose (`https://example.com`, `www.example.com`,
  `mailto:name@example.com`), and a bare email address in
  prose, each with the portable spelling to write instead.
  Ordinary angle brackets stay clean: a template
  placeholder (`<character name>`, `<age, build, hair>`,
  `<file/path>`), a comparison (`a < b`, `<3s`), a generic
  (`List<String>`), an HTML tag and its attributes, and a
  bare domain with no `www.` are not autolinks, and
  existing proper links and images, reference links and
  definitions, and a shortcut reference whose text is the
  address itself are never flagged. Frontmatter, fenced
  code blocks, inline code, HTML comments, and
  backslash-escaped brackets are skipped, while a comment
  shown as inline code stays text. Symlinks are never
  followed and caches are excluded; a file that is not
  valid UTF-8 is an error on that file only, while a
  missing path, non-Markdown file, symlinked `PATH`, or
  library with no skill folders fails the command. Without
  `-o` nothing is written; `-o FILE` writes the text (or
  `--json`) report atomically (temporary file then rename,
  existing permissions kept, parent folders created) with a
  one-line summary, refusing a symlinked destination and
  refusing to overwrite any scanned source file. Exit codes
  mirror the sibling commands: 0 normally, 1 on a read error
  or bad `PATH`, and `--strict` exits 1 on any issue for CI.
  `--json` emits `{path, kind, summary, files}`: per-file
  autolinks (source, line, column, text, kind, target,
  valid flag) and issues, the summary counting files,
  autolinks, uri, email, bare URLs, bare emails, empty,
  valid, malformed, invalid emails, files without
  autolinks, files with issues, issues, and errors.
  Library API: `build_autolinks`, `check_autolinks`,
  `render_autolinks`, `write_autolinks`, `AUTOLINK_KINDS`,
  and the `Autolink`/`AutolinkIssue`/`AutolinksFile`/
  `AutolinksReport` types.

## [0.57.0] - 2026-12-29

### Added

- `skillpack strikethrough PATH [--strict] [--json] [-o FILE]`
  inventories Markdown strikethrough in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the struck text inside the prose —
  the superseded instruction a writer crossed out instead of
  deleting, where one missing tilde leaves the old step
  standing as if it were current. Each span is listed with
  its line range, column, marker, kind (single, double, or
  longer), and text, with nesting and intraword spans
  (``un~~struck~~done``) read as renderers treat them.
  Defects are issues with line numbers: a marker that never
  pairs up (``~~old`` with no close, or a stray ``old~~``),
  an empty span (``~~~~`` standing alone, ``~~ ~~``), a span
  crossing a blank line, markers with a space against the
  text (``~~ old~~``, ``~~old ~~``, ``~~ old ~~`` — strict
  renderers leave those tildes standing), a marker run
  longer than ``~~`` (``~~~old~~~`` inline), and a paired
  single tilde hugging a word on one line (``~old~`` — some
  renderers strike it, some show a subscript, some leave
  the tildes standing, so ``~~old~~`` is the spelling that
  travels). Ordinary tildes stay clean: an approximation
  (``~10s``, ``~5 to ~10``), a range (``5~10``), a home path
  (``~/bin``), an intraword subscript (``H~2~O``), and a
  ``~~~`` fence are not strikethrough. Frontmatter, fenced
  code blocks, inline code (code inside a struck span stays
  part of its text), HTML comments, link destinations and
  other URLs, and backslash-escaped tildes are skipped,
  while a comment shown as inline code stays text. Symlinks
  are never followed and caches are excluded; a file that
  is not valid UTF-8 is an error on that file only, while a
  missing path, non-Markdown file, symlinked `PATH`, or
  library with no skill folders fails the command. Without
  `-o` nothing is written; `-o FILE` writes the text (or
  `--json`) report atomically (temporary file then rename,
  existing permissions kept, parent folders created) with a
  one-line summary, refusing a symlinked destination and
  refusing to overwrite any scanned source file. Exit codes
  mirror the sibling commands: 0 normally, 1 on a read error
  or bad `PATH`, and `--strict` exits 1 on any issue for CI.
  `--json` emits `{path, kind, summary, files}`: per-file
  spans (source, line/end line, column, marker, kind, text,
  words, empty flag) and issues, the summary counting files,
  spans, single, double, longer, empty, unbalanced,
  blank-line spans, spaced, single-tilde, overlong markers,
  files without strikethrough, files with issues, issues,
  and errors. Library API: `build_strikethrough`,
  `check_strikethrough`, `render_strikethrough`,
  `write_strikethrough`, `STRIKETHROUGH_KINDS`, and the
  `StrikethroughSpan`/`StrikethroughIssue`/
  `StrikethroughFile`/`StrikethroughReport` types.

## [0.56.0] - 2026-12-28

### Added

- `skillpack entities PATH [--strict] [--json] [-o FILE]`
  inventories Markdown/HTML entities in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the entities inside the prose — the
  `&amp;`, `&mdash;`, and `&#169;` spellings a writer uses
  for characters Markdown or HTML would otherwise swallow,
  where one typo renders literally for every reader. Each
  entity is listed with its line, column, kind (named,
  numeric, or hex), text as written, and the character it
  decodes to. Defects are issues with line numbers: an
  unknown named entity (`&foo;`, or a case slip such as
  `&Amp;`, with a did-you-mean hint), a malformed numeric or
  hex entity (`&#;`, `&#xZZ;`, `&#12a;`, `&123;` with its
  `#` missing, an empty `&;`, or a code point that cannot
  stand: zero, a surrogate, a control character, a
  noncharacter, or past U+10FFFF), a missing semicolon where one was clearly
  intended (`&copy` before a space, `&copy2026`, `&#169`,
  `&#xA9`), and a bare ampersand that should be `&amp;`
  (`Tom & Jerry`, `fish &chips`). Ordinary prose stays
  clean: an ampersand inside a word is an abbreviation
  (`M&E`, `R&D`), a query string (`?a=1&b=2`) in a link
  destination, an autolink, a bare URL, a reference
  definition, or an `href`/`src` attribute is a URL, `&&`
  is an operator, and a single letter after `&` (`&D`) is
  left alone. Frontmatter, fenced code blocks, inline code,
  HTML comments, and backslash-escaped ampersands are
  skipped, while a comment shown as inline code stays text.
  Symlinks are never followed and caches are excluded; a
  file that is not valid UTF-8 is an error on that file
  only, while a missing path, non-Markdown file, symlinked
  `PATH`, or library with no skill folders fails the
  command. Without `-o` nothing is written; `-o FILE`
  writes the text (or `--json`) report atomically
  (temporary file then rename, existing permissions kept,
  parent folders created) with a one-line summary, refusing
  a symlinked destination and refusing to overwrite any
  scanned source file. Exit codes mirror the sibling
  commands: 0 normally, 1 on a read error or bad `PATH`, and
  `--strict` exits 1 on any issue for CI. `--json` emits
  `{path, kind, summary, files}`: per-file entities
  (source, line, column, text, name, kind, decoded
  character, code point, valid flag) and issues, the
  summary counting files, entities, named, numeric, hex,
  valid, unknown, malformed, missing semicolons, bare
  ampersands, files without entities, files with issues,
  issues, and errors. Library API: `build_entities`,
  `check_entities`, `render_entities`, `write_entities`,
  `ENTITY_KINDS`, and the `Entity`/`EntityIssue`/
  `EntitiesFile`/`EntitiesReport` types.

## [0.55.0] - 2026-12-28

### Added

- `skillpack inline-code PATH [--strict] [--json] [-o FILE]`
  inventories Markdown inline code in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the code inside the prose — the
  commands and file names a reader copies, where one stray
  backtick quietly turns the rest of a paragraph into
  monospace. Pairing follows Markdown's own rule: a run of
  backticks closes only on a run of exactly the same length,
  so a double span can hold a single tick. Each span is
  listed with its line range, column, backtick count, kind
  (single, double, or longer), and text, with Markdown's
  normalisation applied (line breaks become spaces, one
  padding space stripped from each end when both ends are
  padded). Defects are issues with line numbers: a backtick
  run that never pairs up, an empty code span (`` ` ` ``),
  and a span crossing a blank line, where renderers end the
  paragraph and the backticks pair with something unintended
  or not at all. Frontmatter, fenced code blocks, HTML
  comments, and backslash-escaped backticks are skipped,
  while a comment shown as inline code stays text. Symlinks
  are never followed and caches are excluded; a file that is
  not valid UTF-8 is an error on that file only, while a
  missing path, non-Markdown file, symlinked `PATH`, or
  library with no skill folders fails the command. Without
  `-o` nothing is written; `-o FILE` writes the text (or
  `--json`) report atomically (temporary file then rename,
  existing permissions kept, parent folders created) with a
  one-line summary, refusing a symlinked destination and
  refusing to overwrite any scanned source file. Exit codes
  mirror the sibling commands: 0 normally, 1 on a read error
  or bad `PATH`, and `--strict` exits 1 on any issue for CI.
  `--json` emits `{path, kind, summary, files}`: per-file
  spans (source, line/end line, column, ticks, kind, text,
  chars, empty flag) and issues, the summary counting files,
  spans, single, double, longer, empty, unbalanced,
  blank-line spans, files without code, files with issues,
  issues, and errors. Library API: `build_inline_code`,
  `check_inline_code`, `render_inline_code`,
  `write_inline_code`, `INLINE_CODE_KINDS`, and the
  `InlineCodeSpan`/`InlineCodeIssue`/`InlineCodeFile`/
  `InlineCodeReport` types.

## [0.54.0] - 2026-12-28

### Added

- `skillpack emphasis PATH [--strict] [--json] [-o FILE]`
  inventories Markdown emphasis in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the emphasis inside the prose — the
  bolded warnings and italicised terms a reader scans for,
  where one stray `**` quietly bolds the rest of a skill.
  Spans are `*italic*`, `**bold**`, `***bold italic***` (and
  the `_`/`__`/`___` spellings), and `~~strikethrough~~`,
  each listed with its line range, column, marker, kind, and
  text; nesting works as renderers treat it, so
  `**bold *italic* bold**` is two spans. Defects are issues
  with line numbers: a marker that never pairs up (an
  unclosed `**bold`, or a stray closer such as `word**`),
  empty emphasis (`****`, `** **`, `* *`, `~~ ~~`), and a
  span crossing a blank line, where renderers end the
  paragraph and the markers pair with something unintended
  or not at all. Markdown's flanking rules keep ordinary
  prose clean: `2 * 3` and a `*` bullet are not emphasis,
  underscores inside a word are names (`snake_case`,
  `a__b__c`), an underscore run standing alone is a template
  fill-in blank (`______`, `<___>`, `v___`), a single `~` is
  literal, and a thematic break is not a span. Frontmatter,
  fenced code blocks, same-line code spans, HTML comments,
  and backslash-escaped markers are skipped, so emphasis
  shown as an example is not emphasis. Symlinks are never
  followed and caches are excluded; a file that is not valid
  UTF-8 is an error on that file only, while a missing path,
  non-Markdown file, symlinked `PATH`, or library with no
  skill folders fails the command. Without `-o` nothing is
  written; `-o FILE` writes the text (or `--json`) report
  atomically (temporary file then rename, existing
  permissions kept, parent folders created) with a one-line
  summary, refusing a symlinked destination and refusing to
  overwrite any scanned source file. Exit codes mirror the
  sibling commands: 0 normally, 1 on a read error or bad
  `PATH`, and `--strict` exits 1 on any issue for CI.
  `--json` emits `{path, kind, summary, files}`: per-file
  spans (source, line/end line, column, marker, kind, text,
  words, empty flag) and issues, the summary counting files,
  spans, bold, italic, bold+italic, strikethrough, empty,
  unbalanced, blank-line spans, files without emphasis,
  files with issues, issues, and errors. Library API:
  `build_emphasis`, `check_emphasis`, `render_emphasis`,
  `write_emphasis`, `EMPHASIS_KINDS`, and the
  `EmphasisSpan`/`EmphasisIssue`/`EmphasisFile`/`EmphasisReport`
  types.

## [0.53.0] - 2026-12-28

### Added

- `skillpack blockquotes PATH [--strict] [--json] [-o FILE]`
  inventories Markdown blockquotes in a single
  `.md`/`.markdown` file, one skill folder, or a library
  directory and checks the quoted material itself — the
  example prompts, lock templates, and callouts skills use to
  show exact wording. A blockquote is a run of quoted lines
  (up to three leading spaces, one `>` marker per nesting
  level, `> >` and `>>` alike); a plain paragraph line
  straight after quoted text is a lazy continuation and
  belongs to the quote, a quoted blank line keeps a
  multi-paragraph quote together, and a blank line, heading,
  or list ends it. The text report shows each quote's line
  range, depth, and text. A GitHub alert (`[!NOTE]`, `[!TIP]`,
  `[!IMPORTANT]`, `[!WARNING]`, `[!CAUTION]` alone on the
  first quoted line at depth 1) is recognised and named on
  its quote. Defects are issues with line numbers: a quote
  with no text (including an alert marker with no body), a
  nesting depth jump (starting at `>>`, or `>` straight to
  `>>>`; coming back up any number of levels is fine), a
  marker run into its text (`>text`; compact nesting such as
  `>> text` is fine, only the innermost marker is checked),
  an alert marker GitHub does not recognise (`[!FOO]`, or a
  lowercase `[!note]`), and a recognised alert marker where
  GitHub will not honour it (not alone on the first quoted
  line, or nested). Frontmatter, fenced and indented code,
  and HTML comments are skipped, so a quote shown as an
  example is not a quote. Symlinks are never followed and
  caches are excluded; a file that is not valid UTF-8 is an
  error on that file only, while a missing path,
  non-Markdown file, symlinked `PATH`, or library with no
  skill folders fails the command. Without `-o` nothing is
  written; `-o FILE` writes the text (or `--json`) report
  atomically (temporary file then rename, existing
  permissions kept, parent folders created) with a one-line
  summary, refusing a symlinked destination and refusing to
  overwrite any scanned source file. Exit codes mirror the
  sibling commands: 0 normally, 1 on a read error or bad
  `PATH`, and `--strict` exits 1 on any issue for CI.
  `--json` emits `{path, kind, summary, files}`: per-file
  blockquotes (source, start/end lines, depth, quoted lines,
  text, words, empty flag, alert type) and issues, the
  summary counting files, blockquotes, quoted lines, nested
  quotes, alerts, empty quotes, depth jumps, missing spaces,
  unknown alerts, misplaced alerts, files without
  blockquotes, files with issues, issues, and errors.
  Library API: `build_blockquotes`, `check_blockquotes`,
  `render_blockquotes`, `write_blockquotes`, `ALERT_TYPES`,
  and the
  `Blockquote`/`BlockquoteIssue`/`BlockquotesFile`/`BlockquotesReport`
  types.

## [0.52.0] - 2026-12-27

### Added

- `skillpack lists PATH [--strict] [--json] [-o FILE]`
  inventories Markdown lists in a single `.md`/`.markdown`
  file, one skill folder, or a library directory and checks the
  lists themselves — the steps and checklists most skill
  instructions are made of. Items are bullet (`-`, `*`, `+`) and
  ordered (`1.`, `1)`) markers at any indent that belongs to a
  list; a list continues across blank lines, continuation lines,
  and nested items, and ends at a heading, a thematic break, two
  blank lines, or an unindented paragraph after a blank line.
  The text report indents each item by depth so nesting is
  visible. Defects are issues with line numbers: an item with no
  text (including a bare checkbox), an ordered numbering break
  measured from each list's own start number (`3.`/`4.`/`5.` is
  sound; one slip is one issue, not a cascade), bullet markers
  mixed at the same indent in one file (the first marker at an
  indent is that level's marker; different indents may differ),
  and task-list checkbox defects — `[ ]`/`[]` (to do) and
  `[x]`/`[X]` (done) are valid, while `[y]`, `[xx]`, `[  ]`,
  and `[x]run` into its text are not; a bracketed link or
  citation is item text, not a checkbox. Changing the ordered
  delimiter or switching between bullet and ordered at one
  indent starts a new list, as renderers treat it. Frontmatter,
  fenced and indented code, blockquotes, thematic breaks, and
  HTML comments are skipped, so a list shown as an example is
  not a list. Symlinks are never followed and caches are
  excluded; a file that is not valid UTF-8 is an error on that
  file only, while a missing path, non-Markdown file, symlinked
  `PATH`, or library with no skill folders fails the command.
  Without `-o` nothing is written; `-o FILE` writes the text
  (or `--json`) report atomically (temporary file then rename,
  existing permissions kept, parent folders created) with a
  one-line summary, refusing a symlinked destination and
  refusing to overwrite any scanned source file. Exit codes
  mirror the sibling commands: 0 normally, 1 on a read error or
  bad `PATH`, and `--strict` exits 1 on any issue for CI.
  `--json` emits `{path, kind, summary, files}`: per-file items
  (source, line, indent, depth, kind, marker, number, text,
  words, empty flag, task state) and issues, the summary
  counting files, items, bullet/ordered/task items, empty
  items, numbering breaks, mixed markers, bad checkboxes, files
  without lists, files with issues, issues, and errors. Library
  API: `build_lists`, `check_lists`, `render_lists`,
  `write_lists`, and the
  `ListItem`/`ListIssue`/`ListsFile`/`ListsReport` types.

## [0.51.0] - 2026-12-27

### Added

- `skillpack headings PATH [--strict] [--json] [-o FILE]`
  inventories Markdown headings in a single `.md`/`.markdown`
  file, one skill folder, or a library directory and checks the
  heading hierarchy itself — the question `toc`, `outline`, and
  `anchors` use headings for but never ask. Headings are ATX
  (`#` … `######`, up to three spaces of indent, closing hashes
  stripped) plus single-line Setext (`===`/`---` underlines),
  with inline formatting reduced to plain text, and empty
  headings (`##` with no text, closing hashes only, or text that
  reduces to nothing) are inventoried too, where `anchors`/`toc`
  pass over them. The text report indents each heading by level
  so the hierarchy is visible. Defects are issues with line
  numbers: deepening by more than one level from the previous
  heading (h1 straight to h3, skipping h2), a second or later h1
  in one file, and an empty heading. Jumping back up any number
  of levels is fine — h4 straight back to h2 simply closes
  sections — and the first heading in a file sets the starting
  level, so a fragment file beginning at h2 is not faulted for
  it; hierarchy is checked per file and never nests across
  files. Frontmatter, fenced code blocks, and HTML comments are
  skipped, so a heading shown as an example is not a heading.
  Symlinks are never followed and caches are excluded; a file
  that is not valid UTF-8 is an error on that file only, while a
  missing path, non-Markdown file, symlinked `PATH`, or library
  with no skill folders fails the command. Without `-o` nothing
  is written; `-o FILE` writes the text (or `--json`) report
  atomically (temporary file then rename, existing permissions
  kept, parent folders created) with a one-line summary,
  refusing a symlinked destination and refusing to overwrite any
  scanned source file. Exit codes mirror the sibling commands:
  0 normally, 1 on a read error or bad `PATH`, and `--strict`
  exits 1 on any issue for CI. `--json` emits
  `{path, kind, summary, files}`: per-file headings (source,
  line, level, text, ATX/Setext style, words, empty flag) and
  issues, the summary counting files, headings, empty headings,
  skipped levels, multiple h1s, files without headings, files
  with issues, issues, and errors, plus per-level (h1–h6) and
  per-style (atx/setext) counts. Library API: `build_headings`,
  `check_headings` (named so because `toc` already exports an
  `extract_headings` for table-of-contents entries),
  `render_headings`, `write_headings`, and the
  `Heading`/`HeadingIssue`/`HeadingsFile`/`HeadingsReport`
  types.

## [0.50.0] - 2026-12-27

### Added

- `skillpack footnotes PATH [--strict] [--json] [-o FILE]`
  inventories Markdown footnotes in a single `.md`/`.markdown`
  file, one skill folder, or a library directory and checks every
  `[^label]` reference against that file's own `[^label]: text`
  definitions — the references `links` and `anchors` deliberately
  ignore. Definitions may continue on lines indented four spaces
  (or a tab), blank lines between paragraphs included, and a
  reference inside a definition's own text counts, so a note may
  cite another note; the defining label itself is not a reference.
  Labels match case-insensitively, the first definition of a label
  wins, and each referenced definition is numbered by the order
  its label is first referenced, the number a renderer shows
  regardless of the label written. Defects are issues with line
  numbers: a reference with no definition (with a did-you-mean
  suggestion when a close label is defined), a definition nothing
  references, a duplicate definition, a definition with no text,
  and an empty or whitespace-bearing label, which renderers do not
  recognise as a footnote. Frontmatter, fenced code, inline code
  spans, and HTML comments are skipped, and an escaped `\[` is
  literal text. Symlinks are never followed and caches are
  excluded; a file that is not valid UTF-8 is an error on that
  file only, while a missing path, non-Markdown file, symlinked
  `PATH`, or library with no skill folders fails the command.
  Without `-o` nothing is written; `-o FILE` writes the text (or
  `--json`) report atomically (temporary file then rename,
  existing permissions kept, parent folders created) with a
  one-line summary, refusing a symlinked destination and refusing
  to overwrite any scanned source file. Exit codes mirror the
  sibling commands: 0 normally, 1 on a read error or bad `PATH`,
  and `--strict` exits 1 on any issue for CI. `--json` emits
  `{path, kind, summary, files}`: per-file references (source,
  label, line, column, status, rendered number, suggestion),
  definitions (source, label, line range, text, words, reference
  count, rendered number, duplicate/used flags), and issues, the
  summary counting files, references, definitions, unique labels,
  ok/undefined/invalid references, used/unused/duplicate/empty
  definitions, files with issues, issues, and errors. Library
  API: `build_footnotes`, `extract_footnotes`,
  `render_footnotes`, `write_footnotes`, and the
  `FootnoteReference`/`FootnoteDefinition`/`FootnoteIssue`/
  `FootnotesFile`/`FootnotesReport` types.

## [0.49.0] - 2026-12-27

### Changed

- `skillpack links PATH [--strict] [--json] [-o FILE]` is rebuilt
  to the standard of the recent `tables`/`images`/`todos`/`anchors`
  commands. It already inventoried links in a skill or library;
  it now also takes a single `.md`/`.markdown` file, classifies
  every link as relative (internal), external `http(s)://` (or
  protocol-relative `//host`), anchor-only (`#fragment`),
  `mailto:`, other scheme (`tel:`, `ftp:`, …), absolute
  (site-root `/path` listed unchecked, drive-letter and `file:`
  checked), empty, or unresolved, and inventories four spellings:
  inline (`[text](target)`, `<target with spaces>` form and
  titles), reference style (`[text][label]`, collapsed, shortcut;
  every `[label]: target` definition inventoried with title,
  line, use count, and duplicate flag, the first definition
  winning), autolinks (`<https://…>`, `<mailto:…>`,
  `<name@example.com>`), and HTML `<a href="…">`, with image
  references (including a badge nested in a link) still included
  and marked `image`. Relative targets are resolved against the
  linking file's folder with `#fragment`/`?query` stripped and
  the path URL-decoded and must exist on disk (file or folder);
  fragments on same-file or relative Markdown targets are checked
  against headings and explicit HTML anchors with GitHub slug
  rules, as in `anchors`. Defects are issues with line numbers:
  broken relative targets, empty destinations, bare/trailing `#`
  empty fragments, broken fragments, unresolved references,
  duplicate reference definitions, symlink-reached targets
  (never followed), unreadable fragment targets, and
  `http(s)://` targets with no host. Frontmatter, fenced code,
  code spans, and HTML comments are skipped; footnote references
  are not links; external links are never fetched. A file that
  is not valid UTF-8 is an error on that file only; a missing
  path, non-Markdown file, symlinked `PATH`, or library with no
  skill folders fails the command. Without `-o` nothing is
  written; `-o FILE` writes the text (or `--json`) report
  atomically (temporary file then rename, existing permissions
  kept, parent folders created) with a one-line summary, refusing
  a symlinked destination and refusing to overwrite any scanned
  source file. Exit codes now mirror the sibling commands: 0
  normally, 1 on a read error or bad `PATH`, and `--strict`
  exits 1 on any issue for CI (previously a broken link failed
  without `--strict` and `--strict` also failed on external
  links; external links alone no longer fail anything).
  `--json` emits `{path, kind, summary, files, links}`: per-file
  links (source, line, column, text, target, legacy `kind`
  verdict, category, style, reference, title, scheme, image
  flag, existence, status, issues), reference definitions, and
  issues, the summary counting files, links by legacy kind,
  category, and style, images, unique targets, reference
  definitions used/unused, files with issues, issues, and
  errors, and the flat `links` list kept for existing consumers.
  Library API: `build_links`, `extract_links`, `write_links`,
  `LinksFile`, `LinkIssue`, `LinkReference` join the existing
  `check_links`, `render_links`, `LinkEntry`, `LinksReport`.
  Shell completion picks the new `-o` flag up from the parser.
  17 tests in `tests/test_links.py` (10 new).

## [0.48.0] - 2026-12-26

### Added

- `skillpack anchors PATH [--strict] [--json] [-o FILE]`: verify
  every internal `#heading-slug` anchor link in a single Markdown
  file, one skill folder, or a whole library directory — every
  Markdown file under a folder — against the headings it should
  land on. `links` inventories every link as one list; `anchors`
  is the close look at the fragment links alone. Headings are ATX
  plus single-line Setext, inline formatting reduced to plain
  text, with GitHub slug rules exactly as in `toc` (lowercase,
  punctuation stripped, hyphens/underscores kept, spaces become
  hyphens, a repeated slug suffixed `-1`/`-2` in document order
  counting every heading). Repeated slugs are reported as
  duplicate headings (`#workflow` lands on the first twin), and a
  pure-punctuation heading that slugs to the empty string is
  reported as unanchorable. Inline (`[text](#slug)`,
  `[text](other.md#slug)`, `<target>` form and titles),
  reference-style (`[text][label]`, collapsed, shortcut; first
  definition wins), and HTML `<a href="#slug">` spellings are all
  checked; explicit HTML `id`/`name` anchors are inventoried and
  count as valid targets; cross-file links (URL-decoded, query
  ignored) are checked against the target file's headings whether
  or not it is in the scanned tree. Fragment matching is
  case-sensitive, as in a browser, a broken fragment carries a
  did-you-mean suggestion when a close anchor exists, and each
  heading counts the checked links landing on it. Issues, with
  line numbers: broken fragments, duplicate/unanchorable
  headings, bare `#` links, missing, unreadable, or
  symlink-reached target files, unresolved references, and
  duplicate reference definitions; `--strict` exits 1 on any
  issue (CI). External, site-root absolute, non-Markdown, image,
  and footnote links are ignored; frontmatter, fenced code,
  inline code spans, and HTML comments are skipped, and an
  escaped `\[` is literal text. Symlinks are never followed,
  caches excluded. A file that is not valid UTF-8 is an error on
  that file only; a missing path, non-Markdown file, or library
  with no skill folders fails the command. Without `-o` nothing
  is written; `-o FILE` writes the text (or `--json`) report
  atomically (temporary file then rename, existing permissions
  kept, parent folders created) with a one-line summary, refusing
  a symlinked destination and refusing to overwrite any scanned
  source file. Exit 0 normally, 1 on a read error or bad `PATH`.
  `--json` emits `{path, kind, summary, files}`; the summary
  counts files, headings, duplicate headings, explicit anchors,
  links by status and style, same-/cross-file links,
  referenced/unreferenced headings, files with issues, issues,
  and errors. Library API: `build_anchors`, `extract_anchors`,
  `render_anchors`, `write_anchors`, `AnchorsReport`,
  `AnchorsFile`, `AnchorHeading`, `AnchorLink`, `AnchorIssue`,
  `ExplicitAnchor`. Shell completion picks the command up from
  the parser. 29 new tests.

## [0.47.0] - 2026-12-26

### Added

- `skillpack todos PATH [--strict] [--json] [-o FILE]`: inventory
  every `TODO`/`FIXME`/`XXX`/`HACK`/`NOTE` work marker in a single
  Markdown file, one skill folder, or a whole library directory —
  every Markdown file under a folder — with source file, line,
  column, kind, optional owner (`TODO(alice): …`), the text that
  follows the marker (up to the next marker on the line), and its
  context. This is the dedicated inventory behind `lint`'s
  placeholder warning, which stays as it is. Markers are uppercase
  only, so ordinary prose ("note that …"), identifiers (`TODOS`,
  `HACKED`, `my_TODO`), and an escaped `\TODO` do not match.
  Nothing that can hold real unfinished work is skipped:
  frontmatter (the scaffold `description: TODO: …`), fenced code
  blocks, and HTML comments (`<!-- TODO: … -->`, including
  multi-line comments) are scanned and tagged
  `frontmatter`/`code`/`comment`, the rest `prose`; the one
  exclusion is an inline code span in prose, where writing
  `` `TODO` `` is a mention, not a work item. `TODO` and `FIXME`
  are the actionable kinds: `--strict` exits 1 when any of them is
  found (CI), while `XXX`/`HACK`/`NOTE` never fail it alone.
  Symlinks are never followed, caches excluded. A file that is not
  valid UTF-8 is an error on that file only; a missing path,
  non-Markdown file, or library with no skill folders fails the
  command. Without `-o` nothing is written; `-o FILE` writes the
  text (or `--json`) report atomically (temporary file then
  rename, existing permissions kept, parent folders created) with
  a one-line summary, refusing a symlinked destination and
  refusing to overwrite any scanned source file. Exit 0 normally,
  1 on a read error or bad `PATH`. `--json` emits
  `{path, kind, summary, files}`; the summary counts files,
  markers by kind and by context, actionable markers, files with
  markers, and errors. Library API: `build_todos`,
  `extract_todos`, `render_todos`, `write_todos`, `TodosReport`,
  `TodosFile`, `TodoMarker`, `MARKER_KINDS`, `ACTIONABLE_KINDS`.
  Shell completion picks the command up from the parser. 22 new
  tests.

## [0.46.0] - 2026-12-26

### Added

- `skillpack images PATH [--strict] [--json] [-o FILE]`: extract
  every Markdown image reference from a single Markdown file, one
  skill folder, or a whole library directory — every Markdown file
  under a folder — with source file, line, alt text, source, title,
  and local/remote/`data:`/other classification. Inline
  (`![alt](src "title")`, including the `<src with spaces>` form),
  reference-style (`![alt][label]`, collapsed `![alt][]`, shortcut
  `![alt]`; the first definition of a label wins), and HTML
  `<img src alt title>` spellings are all extracted; alt text may
  contain nested brackets. Frontmatter, fenced code blocks, inline
  code spans, and HTML comments are skipped, and remote images are
  classified, never fetched. Defects are reported as issues with
  line numbers instead of being dropped: missing alt attribute
  (HTML), empty/whitespace, generic (`image`, `photo`, …), or
  file-name-repeating alt text, empty/fragment-only sources,
  unresolved references, duplicate reference definitions,
  unsupported schemes, non-image `data:` URIs, and for local
  sources (resolved relative to the referencing file, URL-decoded,
  query/fragment ignored) paths that do not exist, are folders or
  non-regular files, have a non-image extension, or are reached
  through a symlink. Symlinks are never followed, caches excluded.
  A file that is not valid UTF-8 is an error on that file only; a
  missing path, non-Markdown file, or library with no skill folders
  fails the command. Without `-o` nothing is written; `-o FILE`
  writes the text (or `--json`) report atomically (temporary file
  then rename, existing permissions kept, symlinked destination
  refused, parent folders created) with a one-line summary. Exit 0
  normally, 1 on a read error or bad `PATH`, and `--strict` also
  exits 1 when any image has an issue (CI). `--json` emits
  `{path, kind, summary, files}`; the summary counts files, images
  by kind and style, missing alt, broken locals, unique sources,
  local bytes, issues, and errors. Library API: `build_images`,
  `extract_images`, `render_images`, `write_images`,
  `ImagesReport`, `ImagesFile`, `MarkdownImage`, `ImageIssue`.
  Shell completion picks the command up from the parser. 20 new
  tests.

## [0.45.0] - 2026-12-26

### Added

- `skillpack tables PATH [--strict] [--json] [-o FILE]`: extract
  every GitHub-flavoured Markdown table from a single Markdown
  file, one skill folder, or a whole library directory — every
  Markdown file under a folder — with source file, line range,
  headers, column alignments (`left`/`center`/`right`/`none`), and
  body rows as data. Leading/trailing pipes are optional and up to
  three leading spaces are allowed; an escaped pipe (`\|`) and a
  pipe inside a matched backtick code span are cell text, not
  delimiters, and cell text is otherwise kept as written.
  Frontmatter and fenced code blocks are skipped. Defects are
  reported as issues with line numbers instead of being dropped:
  a ragged row is padded with empty cells or truncated to the
  header width (`ragged_row`), a delimiter row whose cell count
  differs from the header is normalised the same way
  (`delimiter_mismatch`), and empty (past the corner column) or duplicate
  (case-insensitive) headers are `empty_header` / `duplicate_header`. Symlinks are
  never followed, caches excluded. A file that is not valid UTF-8
  is an error on that file only; a missing path, non-Markdown
  file, or library with no skill folders fails the command.
  Without `-o` nothing is written; `-o FILE` writes the text (or
  `--json`) report atomically (temporary file then rename,
  existing permissions kept, symlinked destination refused, parent
  folders created) with a one-line summary. Exit 0 normally, 1 on
  a read error or bad `PATH`, and `--strict` also exits 1 when
  any table has an issue (CI). `--json` emits `{path, kind,
  summary, files}`; the summary counts files, tables, rows,
  columns, cells, issues, and errors. Library API: `build_tables`,
  `extract_tables`, `render_tables`, `write_tables`,
  `TablesReport`, `TablesFile`, `MarkdownTable`, `TableIssue`.
  Shell completion picks the command up from the parser. 18 new
  tests.

## [0.44.0] - 2026-12-25

### Added

- `skillpack dupfiles [PATH] [--strict] [--json]`: find duplicate
  file contents across a skill folder or library directory (default:
  current directory), the file-level counterpart to `duplicates`
  (which judges whole skills). Every regular file is grouped by
  byte-identical content — files are grouped by size first and only
  same-size files are hashed (SHA-256, streamed), so unique-size
  files are never read — and each group reports its paths, size per
  copy, copy and redundant-copy counts, and wasted bytes. Empty
  files group together with zero waste; hard links to one inode are
  listed as copies but waste nothing (waste counts distinct
  inodes). Groups sort by wasted bytes, then size, then first path.
  Symlinks are never followed (a symlinked `PATH` is refused,
  symlinked files/folders inside are skipped and counted), caches
  (`__pycache__`, `.git`, `.pytest_cache`, `.mypy_cache`,
  `.ruff_cache`, `.DS_Store`, `Thumbs.db`, `.pyc`/`.pyo`) are
  excluded, and non-regular files are never opened. A file that
  cannot be read, or whose size changes while hashing, is an error
  on that file only; a missing path, a plain file, a directory that
  is neither a skill nor a library, or a folder with no files to
  scan fails the command. Read-only. Exit 0 normally, 1 on a read
  error or bad `PATH`, and `--strict` also exits 1 when any
  duplicate group is found (CI). `--json` emits `{path, kind,
  summary, groups, errors}`. Library API: `find_duplicate_files`,
  `render_dupfiles`, `DupFilesReport`, `DuplicateFileGroup`. Shell
  completion picks the command up from the parser. 17 new tests.

## [0.43.0] - 2026-12-25

### Added

- `skillpack frontmatter PATH [--set KEY=VALUE ...] [--unset KEY ...]
  [--json]`: view one skill's `SKILL.md` frontmatter, or edit it
  safely. `PATH` is a skill folder or its `SKILL.md` file. With no
  edits it prints the parsed fields in file order (lists flow-style)
  plus the frontmatter validation errors and warnings `validate`
  would report — a broken skill can be inspected before fixing it —
  and exits 1 when validation errors exist. `--set KEY=VALUE`
  (repeatable; a value written `[a, b]` is a list, anything else a
  scalar) and `--unset KEY` (repeatable) edit surgically, like
  `bump`: only the named fields' lines change, other fields keep
  their spelling, quoting, and position, comments outside an edited
  field's block survive, a new field is appended after the last
  existing one, and everything from the closing `---` onward — the
  body — is preserved byte for byte, line endings included. Known
  fields (`name`, `description`, `version`, `author`, `tags`) and
  custom fields are both allowed; a custom field earns `validate`'s
  unknown-field warning, never a refusal. The result is validated
  before writing with `validate`'s frontmatter rules (`name`
  present and matching the folder, `description` present and long
  enough, `tags` a list of non-empty tags, no list where a scalar
  belongs): an edit whose result would be invalid is refused with
  the reasons and the file is left untouched, while warnings never
  block and body problems (broken links) stay `validate`'s job.
  Setting a field to its current value writes nothing. A missing
  path, a folder without `SKILL.md`, a file not named `SKILL.md`, a
  symlinked path/folder/`SKILL.md`, non-UTF-8 content, unparseable
  frontmatter, a bad key or multi-line value, setting and unsetting
  one key, and unsetting a field that is not there are all refused;
  the write is atomic (temporary file then rename, permissions
  kept). `--json` emits `{path, skill_file, fields, changed, set,
  unset, errors, warnings, note}`. Library API: `read_frontmatter`,
  `edit_frontmatter`, `render_frontmatter`,
  `parse_frontmatter_value`, `FrontmatterReport`. Shell completion
  picks the command up from the parser. 25 new tests.

## [0.42.0] - 2026-12-25

### Added

- `skillpack codeblocks PATH [--lang LANG] [--json] [-o FILE]`:
  extract every fenced code block (`` ``` `` or `~~~`) from a single
  Markdown file, one skill folder, or a whole library directory —
  every Markdown file under a folder. Each block reports its source
  file, line range (opening to closing fence), language (first word
  of the info string, whole info string kept too), content line and
  UTF-8 byte counts, and the code itself. `--lang LANG` keeps only
  that language, case-insensitively (`--lang ""` only unlabeled
  blocks). CommonMark fence rules as in `outline`: closing fence
  same character, at least as long, no info string, so blocks may
  contain shorter fences; backtick info strings may not contain
  backticks; opening indentation is stripped from content; an
  unclosed fence runs to end of file flagged `closed: false`.
  Indented code blocks are not extracted and frontmatter is
  skipped. Symlinks are never followed, caches excluded. A file
  that is not valid UTF-8 is an error on that file only; a missing
  path, non-Markdown file, or library with no skill folders fails
  the command. Without `-o` nothing is written; `-o FILE` writes
  the text (or `--json`) report atomically (temporary file then
  rename, existing permissions kept, symlinked destination
  refused, parent folders created) with a one-line summary. Exit
  0 when every file read cleanly, 1 otherwise. `--json` emits
  `{path, kind, lang, summary, files}`; the summary counts blocks,
  lines, bytes, blocks per language, unclosed blocks, and errors.
  Library API: `build_codeblocks`, `extract_codeblocks`,
  `render_codeblocks`, `write_codeblocks`, `CodeBlocksReport`,
  `CodeBlocksFile`, `CodeBlock`. Shell completion picks the
  command up from the parser. 16 new tests.

## [0.41.0] - 2026-12-25

### Added

- `skillpack outline PATH [--max-depth N] [--json]`: outline the
  heading structure of a single Markdown file, one skill folder, or
  a whole library directory — every Markdown file under a folder,
  each file's headings (ATX plus single-line Setext) nested as a
  tree with GitHub anchors including duplicate-heading suffixes.
  Every section reports own words (directly under the heading) and
  total words (including subsections), with line ranges; words
  before the first heading are the preamble. Frontmatter, fenced
  code blocks (a `#` inside one is not a heading, and code words do
  not count), HTML comments/tags, and reference-link definitions
  are excluded; links and images count by their label text.
  `--max-depth N` (1–6, default 6) limits listed headings while
  hidden deeper words still roll into ancestor totals and anchors
  still number hidden headings. Symlinks are never followed,
  caches excluded, nothing written. A file that is not valid UTF-8
  is an error on that file only; a missing path, non-Markdown file,
  library with no skill folders, or bad `--max-depth` fails the
  command. Exit 0 when every file read cleanly, 1 otherwise.
  `--json` emits `{path, kind, max_depth, summary, files}` with
  nested sections. Library API: `build_outline`, `parse_outline`,
  `render_outline`, `OutlineReport`, `OutlineFile`,
  `OutlineSection`, `DEFAULT_OUTLINE_MAX_DEPTH`. Shell completion
  picks the command up from the parser. 15 new tests.

## [0.40.0] - 2026-12-24

### Added

- `skillpack links [PATH] [--strict] [--json]`: inventory and check
  every Markdown link in a skill folder or library directory.
  Relative links must exist (`internal`/`broken`), `#anchors` are
  checked against the target file's headings with GitHub slug rules
  including duplicate-heading suffixes (`anchor`/`broken-anchor`),
  external links are listed but never fetched. Code fences/spans
  skipped, reference-style and shortcut links resolved, images
  counted, symlinks never followed, caches skipped, nothing
  written. Exit 1 on any broken link/anchor, `--strict` also fails
  on external links. Library API: `check_links`, `render_links`,
  `LinksReport`, `LinkEntry`. 7 new tests; dogfood on a 45-skill
  library found 577 internal links and caught a genuinely missing
  template file mid-authoring.

## [0.39.0] - 2026-12-24

### Added

- `skillpack tree [PATH] [--depth N] [--sizes] [--json]`: draw one
  skill folder, or a whole library directory (default: current
  directory), as a visual branch tree. Skills carry a valid mark
  (`✓`, with version/author when declared) or an invalid mark
  (`✗` plus the first validation error); supporting files nest
  underneath, and stray folders, loose files, and hidden entries in
  a library are drawn unmarked. Ordering is deterministic: folders
  before files (skills among the folders), each group sorted
  case-insensitively with the exact name as tie-breaker, `SKILL.md`
  first among a skill's files. Symlinks are shown as
  `name -> target` and never followed (broken links included), and
  caches (`__pycache__`, `.git`, `.pytest_cache`, `.DS_Store`,
  `*.pyc`) are excluded, as in `stats`. `--depth N` limits the
  levels drawn below `PATH` (at least 1; cut-off folders get a `…`
  line and `"truncated": true` in JSON); `--sizes` annotates file
  sizes and recursive folder totals — the real totals even where
  `--depth` hides the files inside, symlinks counted at link size.
  A one-line summary (skills valid/invalid, folders, files,
  symlinks, total size with `--sizes`) closes the output. Nothing
  is written. `--json` emits `{path, kind, depth, sizes, summary,
  tree}` with the same nodes (name, root-relative path, kind, size,
  symlink target, valid/version/author/errors, truncated flag,
  children). Exit code: 0 when every skill is valid, 1 when any
  skill is invalid or `PATH`/`--depth` is bad. Library API:
  `build_tree`, `render_tree`, `TreeReport`, `TreeNode`. Shell
  completion picks the command up from the parser. 20 new tests.

## [0.38.0] - 2026-12-24

### Added

- `skillpack prompt PATH [--no-files] [--max-file-bytes N]
  [-o FILE] [--json]`: render one skill folder, or every skill in a
  library directory, as a single self-contained paste-ready prompt
  for assistants that cannot load skill folders. The frontmatter
  becomes a title, a description quote, and a version/author/tags
  line; the instruction body follows verbatim (line endings
  normalised to LF); supporting text files are then inlined sorted
  by relative path, each in a fenced block whose fence is longer
  than any backtick run inside the file. Inlining is conservative
  because the prompt is meant to leave the machine: hidden files
  and folders (`.env`, `.git/`), symlinked files and folders (never
  followed), binary files (NUL byte or invalid UTF-8), and files
  larger than `--max-file-bytes` (default 65536) are listed as
  omitted with their size and reason, never inlined or silently
  truncated; caches are dropped entirely. `--no-files` renders the
  summary and body only, listing supporting files by name and size.
  A skill whose frontmatter does not parse still renders — the
  whole file becomes the body, with a note saying so — and an empty
  body is called out; only an unreadable or non-UTF-8 `SKILL.md`
  is a per-skill error, without stopping the rest of a library
  (library skills are separated by a horizontal rule). By default
  the prompt goes to stdout and nothing is written; `-o FILE`
  writes it (or the `--json` report) and prints a one-line summary;
  errors go to stderr so stdout stays paste-clean. `--json` emits
  `{path, kind, include_files, max_file_bytes, summary, skills,
  markdown}` with per-file included/listed/omitted status. Exit
  code: 0 when every skill rendered, 1 on any error or a bad
  `PATH`/`--max-file-bytes`. Library API: `build_prompt`,
  `render_skill_prompt`, `PromptReport`, `SkillPrompt`,
  `PromptFile`, `DEFAULT_PROMPT_MAX_FILE_BYTES`. Shell completion
  picks the command up from the parser. 17 new tests.

## [0.37.0] - 2026-12-24

### Added

- `skillpack toc PATH [--write] [--json] [--max-depth N]`:
  generate a Markdown table of contents from a skill's `SKILL.md`
  headings, for one skill folder or every skill in a library
  directory. Entries are the H2 headings down to `--max-depth`
  (default 3, at most 6; the H1 title is not listed), rendered as
  a nested list of GitHub anchor links — lowercase, punctuation
  stripped (hyphens/underscores kept), spaces to hyphens, repeated
  headings suffixed `-1`/`-2` in document order counting every
  heading in the file (H1 and deeper-than-`--max-depth` included),
  exactly as GitHub numbers them. Inline formatting (links, code
  spans, emphasis, HTML tags) is reduced to plain text; headings
  inside fenced code blocks, frontmatter, an existing TOC block,
  or indented as code are skipped, and a skill whose frontmatter
  does not parse still gets a TOC. By default the TOC is only
  printed (a library prints each skill's under an HTML-comment
  separator) and nothing is written. `--write` inserts or
  refreshes the block between `<!-- skillpack:toc -->` and
  `<!-- /skillpack:toc -->` markers, creating it after the H1
  (after the frontmatter, or at the top, with no H1) when absent;
  it is idempotent, writes atomically keeping permissions and
  line-ending style, and does not rewrite an already-current
  file. Malformed markers (lone, duplicated, reversed) or a
  symlinked skill folder/`SKILL.md` are per-skill errors leaving
  the file untouched, without stopping the rest; a skill with no
  headings in range has an empty TOC. `--json` emits `{path,
  kind, write, max_depth, summary, skills}` with per-entry level,
  text, anchor, and line. Exit code: 0 when every skill printed
  or was written/unchanged, 1 on any error or a bad
  `PATH`/`--max-depth`. Library API: `generate_toc`,
  `extract_headings`, `render_toc`, `insert_toc`, `github_anchor`,
  `TocReport`, `SkillToc`, `TocEntry`, `TOC_START`, `TOC_END`,
  `DEFAULT_TOC_MAX_DEPTH`. Shell completion picks the command up
  from the parser. 29 new tests.

## [0.36.0] - 2026-12-23

### Added

- `skillpack verify PATH... [--json] [--strict]`: path form of
  `verify`, checking what you were sent before installing it,
  alongside the original `verify [NAME...] [--target DIR]` library
  form (unchanged output; bare names may also be mixed with paths,
  looked up in `--target`). A `.skillpack.zip` archive is read back
  member by member — CRC corruption, unsafe paths (absolute,
  drive-letter, backslash, `..`), duplicate entries, and
  symlinks/non-regular files are problems, and the archive must
  hold exactly one skill folder whose `SKILL.md` parses, declares
  a description, and whose name matches the folder; its SHA-256 is
  reported for out-of-band comparison (a single-skill archive
  carries no recorded hashes). A bundle archive (`export` output)
  additionally requires manifest/folder agreement, per-skill
  name/version agreement with the manifest, lockfile presence
  exactly as the manifest states, and — where the bundled lockfile
  recorded file hashes — archived files matching them, with
  changed/added/removed named per skill. A skill folder path is
  validated and compared against its parent lockfile entry; a
  library directory path runs the whole-library check. Each path
  reports ok/warning/problem with problems and warnings listed;
  one bad path never stops the batch and duplicates are checked
  once. Exit codes: 0 ok, 1 problems, 2 usage (`--target` with no
  bare name). New `--strict` (both forms) promotes warnings —
  unrecorded/no-baseline skills, cache junk inside an archive —
  to failures. `--json` emits `{strict, ok, summary, results}` for
  paths; the name form keeps `{directory, entries, summary}` plus
  `strict`/`ok`. Library API: `verify_paths`, `VerifyPathResult`,
  `VerifyPathsReport`. Shell completion picks `--strict` up from
  the parser. 23 new tests.

## [0.35.0] - 2026-12-23

### Added

- `skillpack fmt PATH [--check] [--diff] [--json]`: format
  `SKILL.md` frontmatter into one canonical shape, for one skill
  folder or every skill in a library directory. Fields are
  reordered (`name`, `description`, `version`, `author`, `tags`,
  then any other fields alphabetically — unknown fields are kept,
  never dropped), block lists become flow style, quoting is
  normalised (unquoted unless quoting keeps the value
  unambiguous: empty, leading punctuation, `: ` or ` #` inside —
  a description containing `: ` is quoted, which strict YAML
  readers require — or a word another YAML reader would take for
  a boolean/number/null/date), exactly one blank line follows the
  frontmatter, line endings become LF, and the file ends with
  exactly one newline. The instruction body is otherwise
  untouched, formatting is idempotent, and an already-canonical
  file is not rewritten. By default changed files are rewritten
  in place; `--check` writes nothing and exits 1 when any skill
  would change (for CI), and `--diff` implies `--check` and
  prints a unified diff per changed skill, with the change
  categories named (field order, spacing/quoting/list style,
  line endings, blank line, final newline). A skill whose
  frontmatter does not parse, contains comment lines formatting
  would drop, holds a value no quoting style can carry, or would
  need writing through a symlinked folder/`SKILL.md` is reported
  as an error and left untouched, without stopping the rest; a
  skill that merely fails validation still formats. Hidden
  folders are skipped. `--json` emits `{path, kind, check,
  any_changes, summary, skills}` (plus per-skill `diff` under
  `--diff`). Library API: `format_skills`, `format_skill_text`,
  `FormatReport`, `SkillFormat`, `FIELD_ORDER`. Shell completion
  picks the command up from the parser. 22 new tests.

## [0.34.0] - 2026-12-23

### Added

- Pins now record what they hold: `skillpack pin NAME... [--target
  DIR] [--json]` / `skillpack unpin NAME...` (pinning itself shipped
  earlier) now store `pinned_version` and `pinned_at` in the
  lockfile entry alongside the `pinned` flag, and `update` keeps
  skipping pinned skills (status `pinned`, dry runs and `--json`
  included, now with `pinned_version` per result). The pinned
  version survives reinstalls, `update --force`, bumps, renames,
  and export/import bundles, so moving the installed version off
  the pin is reported as drift — `list` marks it `[pinned vX,
  installed vY]` (plain `[pinned vX]` otherwise; `pinned` /
  `pinned_version` in `list --json`, which previously showed no pin
  state at all), `show` reports the pinned version/time and a
  `pin drift:` line (`pinned_version` / `pinned_at` /
  `pin_drifted` in JSON), `pin --list` and `outdated` name the
  version held, and a forced update says which version the pin
  still holds. Pinning a drifted skill again re-pins at the
  version now installed (a reported change; otherwise pin/unpin
  stay idempotent no-ops), and unpinning clears the recorded
  version/time with the flag. Backward compatible: lockfiles with
  only the old flag read as pinned at the recorded version,
  malformed `pinned_version` / `pinned_at` values are clear
  errors, and pin metadata without the flag is dropped rather than
  resurrecting a pin. Library API: `LockEntry.pinned_version`,
  `LockEntry.pinned_at`, `LockEntry.effective_pinned_version`,
  `LockEntry.pin_drifted`, and `pinned_version` / `pinned_at` /
  `drifted` on pin, update, outdated, and show results. 13 new
  tests. (This release also carries the 0.33.0 `index` /
  `changelog` / `readme` commands to PyPI.)

## [0.33.0] - 2026-12-22

### Added

- `skillpack index [DIR] [-o FILE] [--title TITLE] [--json]`:
  render the library as a deterministic Markdown index table that
  can be committed as (or pasted into) a README. One row per skill
  — name, description, version, author, recorded install source
  when the lockfile has one, and a status column showing invalid
  skills with their validation errors (shown, never dropped or
  fatal) and warning counts for valid ones. Missing
  version/author/source values render as an em dash. Skills sort
  by name and no timestamp or local directory path is embedded, so
  regenerating an unchanged library produces the identical file.
  Pipes, newlines, backslashes, backticks, and brackets in skill
  content are escaped so a description cannot break the table or
  smuggle in Markdown of its own; hidden folders are skipped and
  an empty library renders an empty index. Without `-o` the index
  goes to stdout and nothing is written; `--json` emits
  `{directory, title, summary, skills}` (to the `-o` file when one
  is given). Library API: `build_skill_index`,
  `render_skill_index`, `write_skill_index`, `SkillIndexReport`,
  `SkillIndexEntry`, `DEFAULT_INDEX_TITLE`. Shell completion picks
  the command up from the parser. 15 new tests.

- `skillpack changelog OLD NEW [-o FILE] [--title TITLE] [--check]
  [--json]`: render what changed between two whole-library
  snapshots as deterministic Markdown for release notes — skills
  added, skills removed, and skills whose version (with
  upgrade/downgrade direction, including version added/removed),
  recorded source, pin state, or description changed, plus an
  unchanged count. Each side may be a skills directory (installed
  folders plus lockfile, so unrecorded folders and orphan lockfile
  entries both count), a freeze file, or a lockfile, in any
  combination: freeze before an upgrade round, then changelog the
  freeze file against the live library. Fields a snapshot shape
  cannot know — a freeze file records no pin state or description,
  an unrecorded folder has no source — compare as unknown and are
  never reported as changed, while a lockfile's omitted pin flag
  reads as unpinned, as it does everywhere else. Skills sort by
  name, no timestamp or local path is embedded in the Markdown,
  and names/sources/titles are escaped against Markdown injection;
  malformed, duplicate, or missing snapshots are clear errors.
  Without `-o` the changelog goes to stdout and nothing is
  written; `--json` emits `{title, old, new, summary,
  any_changes, added, removed, changed, unchanged}`; `--check`
  exits 1 when anything changed, for CI drift gates. Library API:
  `build_changelog`, `render_changelog`, `write_changelog`,
  `load_snapshot`, `ChangelogReport`, `ChangedSkill`,
  `FieldChange`, `LibrarySnapshot`, `SnapshotEntry`,
  `DEFAULT_CHANGELOG_TITLE`. Shell completion picks the command
  up from the parser. 16 new tests.

- `skillpack readme PATH [--write] [--force] [--json]`: generate
  a `README.md` for one skill folder, or for every skill in a
  library directory (subfolders containing `SKILL.md`; hidden
  folders and non-skill folders skipped, a skill folder takes
  precedence over library detection). Title and description come
  from the frontmatter, with version/author/tags when declared, a
  generic install/usage hint, and a sorted file listing with
  sizes — caches/VCS state excluded and the generated `README.md`
  never lists itself, so regenerating an unchanged skill is
  byte-identical; no timestamp or local path is embedded and
  frontmatter content is Markdown-escaped. Without `--write`
  nothing is written (single skill to stdout, library previewed
  under HTML-comment separators); `--write` writes each
  `README.md`, refusing to overwrite an existing one (reported
  skipped, the rest still processed) unless `--force`, and never
  writes through a symlinked `README.md` or into a symlinked
  library subfolder. An invalid skill still gets a README with a
  Validation section listing its errors. Exit code: 0 when every
  skill is valid and nothing was skipped, 1 when any skill is
  invalid, any README was skipped, or PATH is not a
  skill/library. `--json` emits `{path, kind, summary, skills}`
  with per-skill status (`generated`/`written`/`skipped`) and
  reason. Library API: `build_readme`, `render_skill_readme`,
  `write_readme`, `ReadmeReport`, `SkillReadme`,
  `README_FILENAME`. Shell completion picks the command up from
  the parser. 25 new tests.

## [0.32.0] - 2026-12-22

### Added

- `skillpack catalog [DIR] [-o FILE] [--title TITLE]`: render the
  whole library as one self-contained HTML catalog page that can be
  opened in any browser or shared as a single file. Every skill gets
  a card — name, description, version/author, declared tags,
  validation status with errors and warnings (invalid skills are
  shown, never dropped or fatal), file and `SKILL.md` word counts,
  and the recorded install source when the lockfile has one. A
  search box plus status and tag filters narrow the cards in place
  via inline JavaScript; the page carries inline CSS/JS only, with
  no external assets, fonts, or network requests. All user content
  (title, names, descriptions, tags, errors, sources) is
  HTML-escaped, ordering is deterministic (skills by name, filter
  tags alphabetical, no timestamp), hidden folders are skipped, and
  an empty library renders an empty page. Without `-o` the page
  goes to stdout. Library API: `build_catalog`, `render_catalog`,
  `write_catalog`, `CatalogReport`, `CatalogEntry`,
  `DEFAULT_CATALOG_TITLE`. Shell completion picks the command up
  from the parser. 13 new tests.

- `skillpack prune [DIR] [--dry-run] [--json]` extended: the skills
  directory is now the positional `DIR` argument (`--target DIR`
  kept as the older spelling; naming two different directories is
  a usage error, exit 2). Prune now also clears `.mypy_cache` /
  `.ruff_cache` folders, `Thumbs.db`, and stray `.pyc`/`.pyo`
  bytecode alongside `__pycache__` / `.pytest_cache` / `.DS_Store`;
  folders holding only caches are removed whole instead of being
  left empty, and empty sub-folders inside a skill folder are
  pruned while the skill itself never is. Hidden folders inside a
  skill (its `.git` internals) are no longer entered, symlinks are
  never followed (a symlinked `__pycache__` is left alone), and
  each item reports the bytes it reclaims — `--json` gains
  `total_bytes`, a per-kind `summary`, and per-item `bytes`.
  Exit codes documented: 0 clean/pruned (dry-run findings
  included), 1 missing directory or delete failure, 2 contradictory
  directories. Library API: `CACHE_DIRS`, `CACHE_FILES`,
  `CACHE_SUFFIXES` exported alongside `prune_library`. 8 new tests.

## [0.31.1] - 2026-12-21

### Changed

- PyPI distribution renamed to `skill-pack` (`pip install skill-pack`);
  the installed command remains `skillpack`.

## [0.31.0] - 2026-12-21

### Added

- `skillpack coverage [DIR] [--strict] [--min N] [--json]`:
  report what each installed skill is still missing before it
  is a complete, shareable package. Every skill is checked
  against eight fixed items — description, version, author,
  tags, template file, example (file or body heading),
  supporting-files, references (a Markdown link in the body)
  — scored as the percentage present, listed
  most-incomplete first with missing items named, plus a
  library summary (complete/incomplete, mean score, per-item
  counts). Exit code is 0 by default; `--strict` exits 1
  when any skill is incomplete and `--min N` (0-100) when
  any skill scores below N, so CI can gate on a completeness
  floor. Folders without a `SKILL.md` and hidden folders are
  skipped, invalid folders still take part, caches never
  count as supporting files. Read-only; `--json` emits
  `{directory, checks, summary, skills}`. Library API:
  `library_coverage`, `CoverageReport`, `SkillCoverage`,
  `COVERAGE_CHECKS`. Shell completion picks the command up
  from the parser. 15 new tests.

- `skillpack duplicates [DIR] [--threshold T] [--json]`: find
  near-duplicate installed skills — the opposite of `related`'s
  discovery question. Every pair is compared three ways,
  strongest evidence first: identical normalised `SKILL.md`
  body hash (`exact-body`, similarity 1.0; frontmatter may
  differ, cosmetic whitespace ignored), or description/body
  token-set Jaccard similarity (case-folded word tokens, shared
  over distinct) at or above `--threshold` (default 0.8, must be
  greater than 0 and at most 1; `similar-description` /
  `similar-body`, an exact body superseding `similar-body`).
  Each pair is reported once with its overall similarity,
  reasons, and both component scores, strongest first, and
  pairs group into connected clusters so three copies read as
  one group. Empty bodies/descriptions never match, folders
  without a `SKILL.md` and hidden folders are skipped, and
  invalid folders still take part. Exit code is 1 when any
  duplicate pair is found and 0 when the library is clean, so
  CI can gate on redundancy. Read-only; `--json` emits
  `{directory, threshold, summary, pairs, groups}`. Library
  API: `find_duplicates`, `DuplicateReport`, `DuplicatePair`.
  Shell completion picks the command up from the parser. 22 new
  tests.

## [0.30.0] - 2026-12-21

### Added

- `skillpack related NAME [--target DIR] [--limit N] [--json]`:
  recommend installed skills related to one skill, scored
  transparently from three signals, strongest first — shared
  declared tags (10 points each, case-insensitive as in `tags`),
  direct references either way under `graph`'s definition
  (8 points per direction, 16 for a mutual cross-reference), and
  shared meaningful description keywords (1 point each, capped
  at 5 so a wordy description never outranks a shared tag;
  stopwords and generic skill vocabulary removed). Ranked by
  score with alphabetical ties, every recommendation carrying
  its reasons (shared tags, reference directions, shared words);
  the named skill never recommends itself, zero scores are
  dropped, and no match is an empty list (exit 0), not an error.
  `--limit` caps the list (default 10); a path-like or unknown
  name, a missing directory, and a limit below 1 are plain
  errors as in `show`. Read-only; `--json` emits
  `{directory, name, limit, related}`. Library API:
  `related_skills`, `RelatedReport`, `RelatedSkill`. 12 new tests.

## [0.29.0] - 2026-12-20

### Added

- `tags` frontmatter, end to end: a skill may declare finding-aid
  tags in `SKILL.md` as a YAML list — flow style
  (`tags: [video, budget]`) or block style (`tags:` plus indented
  `-` items); the frontmatter parser now reads flat string lists
  (quoted items included) alongside scalars, and scalar consumers
  no longer crash on a list written where a scalar belongs.
  `validate` recognises `tags` as a known field: a scalar value or
  an empty entry is an error (search would silently lose it), while
  an empty list, duplicates (case-insensitive, de-duplicated keeping
  the first spelling), non-portable tags (lowercase letters, digits,
  single hyphens — `video-editing`, `4k`), and more than 10 tags
  warn without failing; a list where `name`/`description`/
  `version`/`author` belongs is likewise an error. `registry build`
  carries each skill's declared tags into the index entries it
  writes, so `search` by tag works for locally built registries,
  and installed skills are matched by their declared tags too.
  Tags surface in `show` (human and `--json`, plus
  `SkillDetail.tags`), `list` (human suffix and `--json`), and
  `validate --json`; library API gains `ValidationResult.tags`,
  `SkillInfo.tags`, and `text_field`. The bundled `video-captions`
  example declares tags. 24 new tests.

- `skillpack tags [DIR] [--json]`: the library-wide tag census —
  every distinct declared tag with the installed skills carrying
  it, most-used first (alphabetical ties), plus the untagged
  skills by name and a tagged/untagged/distinct summary, so
  coverage gaps and near-duplicate spellings show at a glance.
  Counting is case-insensitive like validation's de-duplication
  (`Video` + `video` on different skills are one tag, first
  spelling shown, a skill counts once per tag); invalid folders
  are counted with the invalid total in the summary. Defaults to
  the configured skills directory; `--json` emits
  `{directory, summary, tags, untagged}`. Library API:
  `library_tags`, `TagReport`, `TagCount`. 7 new tests.

## [0.28.0] - 2026-12-20

### Added

- Bump a skill's version properly: `skillpack bump NAME...
  [major|minor|patch] [--target DIR] [--dry-run] [--json]` steps
  every named skill's declared version by the same part (default
  patch; the part goes after the names), and `skillpack bump NAME
  --set X.Y.Z` sets one skill's exact version instead. Only the
  `version:` line in SKILL.md changes — spacing, quoting, trailing
  comment, and line endings kept, body and other fields preserved
  byte-for-byte (CRLF files stay CRLF) — and a recorded install's
  lockfile version and SKILL.md hash refresh with it, so `verify`
  stays clean after a bump while drift in other files still shows
  instead of being blessed; source, install time, and pin are
  preserved, and an unrecorded skill bumps and stays unrecorded.
  `--set` inserts the version line (after `description:`) when a
  skill declares none, may move a version down, but refuses the
  version already declared; arithmetic requires strict
  MAJOR.MINOR.PATCH, so a pre-release version (`1.2.3-beta`) is
  refused with a pointer to `--set`, as are a missing version, a
  symlinked folder or SKILL.md, and path-like names. A skill
  invalid for other reasons still bumps — only what bump depends
  on can refuse it — and a corrupt lockfile refuses before
  anything is written. Batches attempt every name; exit code 1
  when any name failed, 2 for `--set` with several names or with
  a part. `--dry-run` reports the would-be versions and writes
  neither file. Library API: `bump_skill`, `bump_skills`,
  `bump_version`, `BumpResult`, `BumpReport`, `BUMP_PARTS`.
  20 new tests.

## [0.27.0] - 2026-12-19

### Added

- Prune the junk out of the library: `skillpack prune [--target DIR]
  [--dry-run] [--json]` removes what `doctor` can only report —
  orphan lockfile entries whose folder is gone (so `update` can no
  longer resurrect a skill deleted by hand, and `outdated`/`verify`
  stop reporting it forever), empty folders holding no files at any
  depth, broken symlinks, and caches (`__pycache__`, `.pytest_cache`,
  `.DS_Store`) at the top level and inside skill folders. Anything
  with real content is never touched: folders holding files (valid
  skill or not), stray files, working symlinks, and hidden folders
  stay exactly as found. `--dry-run` reports the identical list and
  deletes nothing; a missing directory is an error rather than a
  silent success. Library API: `prune_library`, `PruneReport`,
  `PruneItem`. 10 new tests.

## [0.26.0] - 2026-12-19

### Added

- Pin a known-good version: `skillpack pin NAME... [--target DIR]
  [--json]` marks a recorded install pinned in the lockfile, and
  `skillpack update` then skips it (status `pinned`, dry runs
  included, summary and `--json` included) whatever its source now
  holds — a bulk update can never move a skill you deliberately
  froze. `update --force` is the explicit override and keeps the
  pin, so the next plain update skips it again; `skillpack unpin
  NAME...` removes the hold, and bare `skillpack pin` (or
  `pin --list`) lists the pins. Only recorded installs can be
  pinned (the pin lives in the lockfile entry; an unrecorded folder
  is told to reinstall once to record its source), pinning requires
  the folder to be present while unpinning works from the entry
  alone, and both are idempotent — already-pinned / not-pinned is a
  reported no-op. Batches attempt every name; exit code 1 when any
  name failed. `outdated` still reports a pinned skill's freshness
  (`pinned: true` in JSON, `[pinned]` marker in text) but a pinned
  outdated skill alone no longer makes it exit 1 — a deliberate
  hold is not an action item; only unpinned outdated skills fail
  the check (`any_outdated` follows the same rule,
  `any_pinned_outdated` is new). The pin survives reinstalls,
  forced updates, renames, and export/import bundles, `show`
  reports it, and `LockEntry` gains `pinned` (serialized only when
  true, so pre-pin lockfiles read back unpinned and unpinned
  entries are unchanged). Library: `pin_skill`, `unpin_skill`,
  `pin_skills`, `unpin_skills`, `list_pins`, `pinned_names`,
  `PinResult`, `PinReport`; `record_install` preserves the pin
  unless `pinned=` is passed explicitly.

## [0.25.0] - 2026-12-19

### Added

- Library recipe: `skillpack freeze [--target DIR] [--output FILE]
  [--force] [--json]` records each installed skill's name, recorded
  source, and version as one small JSON file (stdout when no
  `--output`, so it pipes), and `skillpack restore FILE [--target
  DIR] [--dry-run] [--force] [--json]` re-installs every entry from
  its recorded source — local folder, archive, or `github:` spec —
  through the same install path as `install`/`update`, so
  validation, lockfile recording, and install hashes behave exactly
  as a manual install. Where `export` backs up the folders, freeze
  is the shareable recipe: commit it, carry it to a new machine,
  rebuild the same library. Every entry is attempted (one dead
  source never blocks the rest), already-installed skills are
  skipped unless `--force`, `--dry-run` previews and writes
  nothing, and a source that now declares a different skill name
  than the freeze recorded is refused before installing. Folders
  with no lockfile entry are named as unrecorded rather than
  silently dropped. Exit code 1 when a freeze would be empty or
  any restore entry failed. Library: `freeze_library`,
  `write_freeze`, `read_freeze`, `restore_freeze`, `FreezeEntry`,
  `FreezeReport`, `RestoreEntry`, `RestoreReport`.

## [0.24.0] - 2026-12-19

### Added

- Install integrity: every `install` and `update` now records a
  SHA-256 for each installed file in the lockfile, and the new
  `skillpack verify [NAME...] [--target DIR] [--json]` command
  recomputes them, naming files changed, added, or removed since
  install — hand edits, deleted templates, and dropped-in extras
  are visible before they bite. Statuses: `ok`, `modified`,
  `missing` (recorded, folder gone), `no-baseline` (installed
  before hashes existed; reinstall or `update --force` records
  one), and `unrecorded`. Caches (`__pycache__`, `.pyc`,
  `.DS_Store`, VCS dirs) never count as drift, symlinks are hashed
  by link target without following them, `rename` re-records
  hashes for the rewritten name, and export/import bundles carry
  the hashes with the lockfile. Read-only; exit code 1 when any
  skill is modified or missing. Library: `verify_library`,
  `VerifyReport`, `VerifyEntry`, `hash_skill_files`; `LockEntry`
  gains an optional `files` record (older lockfiles still read).

## [0.23.0] - 2026-12-18

### Added

- Batch update: `skillpack update [NAME...] [--target DIR]
  [--dry-run] [--force] [--index FILE] [--json]`, mirroring batch
  install. Several names update in one run — every requested skill
  is attempted in order (duplicates once), one failure (unknown
  name, deleted or invalid recorded source) is reported and the
  rest still update, with a per-skill verdict, a summary line, and
  exit code 1 if any skill failed. Bare `update` still updates
  every recorded skill, and now also reports installed folders with
  no lockfile entry as `skipped-no-source` instead of ignoring
  them; naming an unrecorded skill reports the same skip, not a
  failure. A skill whose recorded local source declares the
  installed version (or an older one — update never silently
  downgrades) is `up-to-date` and not re-installed; `--force`
  reinstalls anyway, for content changed without a version bump
  and for deliberate rollbacks. Versionless sources still
  reinstall, a missing installed folder is still restored, and a
  skill renamed after install now updates under its recorded new
  name (staged copy renamed, folder and frontmatter together)
  instead of resurrecting the old name beside it. Reinstalls are
  staged and validated in a temporary folder before swapping in,
  so a failed update never clobbers the installed copy.
  `--dry-run` writes nothing — no skill folder, no lockfile entry,
  not even the target directory: versions are compared as
  `outdated` compares them (recorded local source re-read, plus
  the registry index via `--index` or the default registry),
  reporting `would-update` or `up-to-date`, and a gone/invalid
  source reports the failure a real update would hit. GitHub
  sources are never fetched in a dry run: a registry entry proving
  a newer version reports `would-update`, otherwise the honest
  verdict is `would-check`; a real update always fetches a GitHub
  source rather than trusting a matching registry entry, which can
  lag the repository. `--json` emits `{target, dry_run, force,
  count, summary, results}` with per-skill `status`, `ok`,
  `source`, `previous_version`, `version`, `available_version`,
  `checked_via`, `destination`, `detail`, and `error`. Single-skill
  human output stays recognisable (`updated: <name> v<old> ->
  v<new> (from <source>)`), now followed by the summary line.
  Library API: `update_skills`, `UpdateReport`, `UpdateResult`
  (new `skillpack.update` module, which also holds the one
  install-from-source path shared by `install` and `update`).
  24 new tests.

## [0.22.0] - 2026-12-18

### Added

- Batch install: `skillpack install SOURCE... [--target DIR]
  [--force] [--dry-run] [--json]` now accepts several sources at
  once — folders, `.skillpack.zip` archives, and `github:` specs
  mixed freely. Every source is attempted in order; one failure
  (invalid skill, destination taken, unreadable source) is reported
  and the rest still install, with a `N/M installed` summary and
  exit code 1 if any source failed. A skill repeated inside one
  batch fails on its second occurrence unless `--force`, exactly
  as installing it twice would. `--json` now also covers real
  installs (previously dry-run only): each result carries `source`,
  `ok`, and on success `name`, `destination`, `version`, and the
  `recorded_source` written to the lockfile, or `error` on failure;
  a single source keeps the plain-object shape, a batch wraps as
  `{count, installed, results}`. `--dry-run` previews a whole batch
  the same way (`{count, ready, results}`, unreadable sources as
  `status: "error"` rows) and installs nothing. Single-source
  human output is unchanged (`installed: <path>`).

## [0.21.0] - 2026-12-18

### Added

- A deeper GitHub finder: `skillpack find KEYWORD... [--limit N]
  [--sort stars|updated|best-match] [--min-stars N] [--json]`.
  `--sort` orders by stars (the previous behaviour, still the
  default), most recently updated, or GitHub's best-match
  relevance (sent as no `sort` parameter, which is how the API
  spells it). `--min-stars` sets a star floor, sent as a
  `stars:>=N` search qualifier so the limit is spent on qualifying
  repositories and re-checked client-side. `--json` emits
  `{keyword, count, results}` for tooling, each result including
  its `install_hint`; an empty search is valid JSON with
  `count: 0`. Results now also carry `updated_at`, `pushed_at`,
  `topics`, `language`, and the license SPDX identifier from the
  search payload (empty when GitHub omits them), shown in human
  output as an updated date plus topics/language/license, and
  exposed via `RepoResult.to_dict()`. `--limit` below 1 and
  `--min-stars` below 0 fail with a clear error before any
  request. Library API: `find_skills(..., sort=..., min_stars=...)`
  and `FIND_SORTS`. 14 new tests.

## [0.20.0] - 2026-12-18

### Added

- `skillpack preview SOURCE [--target DIR] [--files] [--json]` —
  preview an install without performing it, for every source
  `install` accepts: a local folder, a `.skillpack.zip` archive,
  or a `github:owner/repo[/path][@ref]` spec (downloaded to a
  temporary folder, never into the skills directory). Reports the
  skill's name, description, version, and author; validation
  judged exactly as `install` would judge it, with errors and
  warnings (an invalid skill is reported, not raised — seeing why
  it would be refused is the point); the files and total size that
  would arrive, caches excluded; the destination; and the source
  string `install` would record in the lockfile. One verdict:
  `ready`, `blocked-invalid`, `blocked-exists` (destination taken,
  `install` would need `--force`), or `blocked-same-folder`
  (source already is the destination). Exit 0 only when a plain
  install would succeed, so scripts can gate on it. Nothing is
  written — no destination folder, no lockfile entry, not even the
  target directory. A source that cannot be read at all (missing
  folder/archive, unsafe or malformed archive, unparseable GitHub
  spec, a repo with no skill or several skills and no path) fails
  with the same error `install` would give. `skillpack install
  SOURCE --dry-run [--json]` runs the same preview. Library API:
  `preview_install`, `PreviewResult`. 13 new tests.

## [0.19.1] - 2026-12-17

### Changed

- Packaging metadata completed for PyPI: project URLs
  (homepage, repository, issues, changelog), fuller
  classifiers and keywords, a concise summary, and a
  `MANIFEST.in` so the source distribution ships the
  changelog, contributing guide, examples, and tests.
  README install instructions now lead with
  `pip install skillpack`.

## [0.19.0] - 2026-12-17

### Added

- `skillpack graph [DIR] [--strict] [--json]` — the reference
  graph of a skills directory, read-only: which skills point at
  which, so hubs, orphans, and loops stop being invisible. Per
  skill, outgoing references and referenced-by count; plus orphan
  skills (no references in either direction), hub skills (most
  referenced, ties included), reference cycles (deterministic
  DFS, each listed once), and broken references. A reference is
  defined exactly: the scanned text is each skill's `SKILL.md`
  body (frontmatter excluded) plus supporting `.md` files; a
  distinctive name (hyphen, underscore, or digit, e.g.
  `credit-saver`) counts on any whole-token mention — plain text,
  backticks, or a relative link — while a single-plain-word name
  (`studio`, `pacing`) counts only in backticks or as a relative
  link, never as bare prose. Self-references are ignored.
  Broken references are reported only for a markdown link to
  exactly a sibling skill folder (`../missing-skill/` or
  `../missing-skill/SKILL.md`) that does not exist; backticked
  hyphenated names matching no skill are deliberately not
  reported, since in real libraries they are usually style ids,
  flags, or file names and flagging them would be mostly false
  positives. Exit 1 on a broken reference; cycles are listed but
  exit 0 by default (skills cross-referencing each other is
  normal) unless `--strict` gates on them. Invalid skills are
  included with their errors, as in `audit`, without affecting
  the exit code; an empty directory is an empty graph. The
  directory defaults to the configured skills directory, as with
  `audit`/`doctor`, and shell completion picks the command up
  automatically. Library API: `skill_graph`, `GraphReport`,
  `SkillNode`, `GraphEdge`, `BrokenReference`. 17 new tests.

## [0.18.0] - 2026-12-17

### Added

- `skillpack audit [DIR] [--strict] [--json]` — one release gate
  for a whole skills directory: runs validation, `doctor`, and
  `lint` over every skill and reports one verdict per skill
  (errors/warnings, lint findings with file and line), directory
  issues, and a library grade (A clean, B warnings only, C some
  errors, D mostly broken). Exit 0 only when the library is
  healthy; `--strict` also fails on warnings, for CI. Library API:
  `audit`, `AuditReport`, `SkillAudit`. 6 new tests.

## [0.17.0] - 2026-12-17

### Added

- `skillpack lint PATH... [--strict] [--json]` — content-quality
  lint for skill authors, beyond structural validation.
  `validate` answers "is this a skill at all" and `doctor`
  health-checks a directory; `lint` catches what makes a skill
  confusing for the model that loads it: broken relative links
  in supporting markdown files (templates, examples, catalogues —
  `validate` only follows `SKILL.md`; links in code blocks or
  inline code are examples, external/anchor links ignored),
  placeholder text left behind (TODO/TBD/FIXME/XXX/lorem ipsum,
  reported with file and line), a description that never says
  *when* to use the skill, heading problems in any markdown file
  (skipped levels, duplicate headings, empty sections — a parent
  section with subsections is not empty), `SKILL.md` with no
  top-level `#` title or more than one, and orphan supporting
  markdown files that nothing references. Validation errors and
  warnings are included as lint issues so one command gives the
  full picture; read-only, warnings fail only under `--strict`,
  `--json` emits one object per path. Library API: `lint_skill`,
  `lint_skills`, `LintResult`, `LintIssue`. 13 new tests.
- `CONTRIBUTING.md` (setup, change shape, universal rule, style)
  and GitHub issue templates for bug reports and feature
  requests.

## [0.16.0] - 2026-12-17

### Added

- `skillpack show NAME [--target DIR] [--json] [--files] [--body]` —
  inspect one installed skill in detail, read-only (`list` only names
  skills, `inspect` is for archives). The report covers description,
  declared version/author, path, the recorded lockfile source with
  the version and time it was installed at (or `unrecorded` when
  there is no lockfile entry), validation status with errors and
  warnings listed, file count and total bytes with caches excluded
  (the same exclusions as `stats`/`pack`), and SKILL.md lines/words.
  `--files` lists every file with its size, `SKILL.md` included,
  sorted by relative path; `--body` prints the SKILL.md body after
  the frontmatter (the whole file when the frontmatter does not
  parse). An invalid skill is still shown with its errors attached
  and exits 0 — inspecting a broken install is when the detail
  matters. `NAME` must be a plain folder name directly inside the
  skills directory (the configured directory by default, as with
  `rename`/`remove`): paths/traversal, symlinks, a missing folder,
  and a folder without `SKILL.md` are refused with a non-zero exit.
  `--json` emits the same fields machine-readably, with the file
  list and body included only when `--files`/`--body` are passed.
  Library API: `show_skill`, `SkillDetail`, `SkillFile`. The README
  also gains a short finder demo: finding the filmmaking-skills pack
  on GitHub, installing one skill from it, and confirming the result
  with `show`.

## [0.15.0] - 2026-12-17

### Added

- `skillpack rename OLD NEW [--target DIR] [--dry-run] [--json]` —
  rename an installed skill properly instead of by hand, where the
  folder name, the `name:` field in `SKILL.md` frontmatter, and the
  lockfile entry must all agree or the skill breaks or `update`
  loses it. All three move together: the folder is renamed, only
  the frontmatter `name:` line is rewritten (quoting, spacing, line
  ending, other fields, and body preserved exactly), and the
  lockfile entry moves to the new name keeping its recorded source,
  version, and install time. `OLD` must be a plain folder name for
  an installed skill directly inside the skills directory — paths,
  symlinks, and folders without a `SKILL.md` (or with unparseable
  frontmatter / no `name` field) are refused, as with `remove`;
  `NEW` must be a portable skill name (lowercase letters, digits,
  single hyphens, starting with a letter) and not already taken by
  a folder or a lockfile entry. An unrecorded skill renames fine
  and stays unrecorded. `--dry-run` runs every check and reports
  without changing anything; if the frontmatter rewrite or
  lockfile move fails after the folder has moved, the folder (and
  frontmatter) is rolled back. Library API: `rename_skill`,
  `RenameResult`, `rename_install`.

## [0.14.0] - 2026-12-17

### Added

- `skillpack stats [DIRECTORY] [--sort name|size|words] [--json]` —
  measure a skills library instead of just naming (`list`) or
  health-checking (`doctor`) it, read-only and offline. Per skill:
  total bytes and file count with caches/VCS excluded (the same
  exclusions as `pack`), supporting-file count, SKILL.md lines and
  words (the instruction text an assistant would load), version,
  author, and the recorded lockfile source classified as GitHub,
  local folder, archive, or unrecorded. The summary reports
  valid/invalid counts, version/author/recorded coverage, the source
  breakdown, library totals, and the largest and longest skills.
  Invalid folders are measured with their validation errors attached
  rather than skipped, and lockfile entries whose folder is gone are
  named as orphans with the `skillpack remove` cleanup. Symlinked
  directories are not followed, so a link loop cannot hang the walk.
  Library API: `library_stats`, `LibraryStats`, `SkillStats`.

## [0.13.0] - 2026-12-16

### Added

- `skillpack outdated [DIRECTORY] [--index FILE] [--json]` — report
  which installed skills have a newer version available, without
  updating (or writing) anything, so `update` stops being a blind
  re-install. Installed skills are the folders in the directory
  union the lockfile entries; the installed version is the folder's
  frontmatter version, or the lockfile's when the folder is gone.
  The available version is the highest of two offline candidates:
  the recorded local source re-read (a source folder's current
  version, or a `.skillpack.zip` archive's via `inspect`), and the
  registry index entry of the same name (`--index FILE` must exist
  and parse; the default registry is used only when it exists).
  GitHub sources are never fetched — the registry is the offline
  way to know their latest version. Statuses: `outdated`,
  `up-to-date`, `ahead`, `unknown` (missing/unparseable version,
  source gone or unreadable, GitHub source with no registry entry —
  always with the reason), `missing` (lockfile entry, folder gone),
  and `unrecorded` (folder with no lockfile entry and no comparison
  possible; when the registry does allow one, the comparison status
  wins and the detail notes the missing record). Version comparison
  is numeric dotted parts with an optional leading `v`, missing
  parts counting as 0 (`1.2` == `1.2.0`, `1.10` > `1.9`), and
  prerelease/build suffixes ignored for ordering. Exit code is 1
  when any skill is outdated and 0 otherwise (missing/unknown do
  not fail), for CI and startup checks; `--json` emits the full
  report with per-status summary counts. Library API:
  `check_outdated`, `OutdatedEntry`, `OutdatedReport`.

## [0.12.0] - 2026-12-16

### Added

- `skillpack diff LEFT RIGHT [--json]` — compare two skills file by
  file before installing an update or accepting a shared copy. Each
  side is a skill folder or a `.skillpack.zip` archive made by `pack`
  (the archive's top-level folder is stripped, so a folder and its own
  archive compare identical; folder-vs-folder, folder-vs-archive, and
  archive-vs-archive all work). Files are reported as added, removed,
  or changed — caches and VCS folders ignored, as in `pack` — with a
  bounded unified diff (200 lines per file, truncation counted) for
  text files and size + SHA-256 for binary files, and `SKILL.md`
  frontmatter `name`/`version`/`description` changes called out
  separately so a version bump or rewritten routing description is
  visible at a glance. Neither side must be a valid skill: a missing
  or broken `SKILL.md` is itself reported as a difference. Exit codes
  follow `diff(1)`: 0 identical, 1 different, 2 when the comparison
  could not be made (missing path, non-zip file, unsafe or
  multi-skill archive, symlink), so scripts can tell "changed" from
  "broken". `--json` emits the full report (summary counts,
  frontmatter changes, per-file status/sizes/hashes/diffs, unchanged
  list). Library API: `diff_skills`, `DiffResult`, `FileDiff`,
  `FrontmatterChange`.

## [0.11.0] - 2026-12-16

### Added

- `skillpack export ARCHIVE [--directory DIR] [--json]` and
  `skillpack import ARCHIVE [--target DIR] [--force] [--json]` —
  back up or move a whole skills directory as one deterministic zip
  (sorted entries, fixed timestamps/permissions like `pack`, caches
  and VCS folders excluded). Export includes only valid skill folders
  (invalid ones are skipped and reported, never silently dropped),
  the `.skillpack-lock.json` entries for the exported skills, and an
  embedded `skillpack-bundle.json` manifest listing each skill's
  name, version, and recorded source; it prints the archive SHA-256.
  Import is all-or-nothing: absolute/traversing/backslash paths,
  symlinks, duplicate entries, a manifest that disagrees with the
  folders inside, any invalid skill, or (without `--force`) any
  already-installed skill refuses the whole bundle before anything
  is installed. Lockfile entries for the imported skills are
  restored and merged with the target's existing entries, so
  `update` keeps working after a move. Library API: `export_bundle`,
  `import_bundle`, `BundleSkill`, `ExportResult`, `ImportResult`.

## [0.10.0] - 2026-12-16

### Added

- `skillpack remove NAME [NAME...] [--target DIR] [--dry-run] [--json]`
  — the missing half of the install lifecycle: delete an installed
  skill's folder and forget its lockfile entry, so `update` cannot
  resurrect it. Leftover lockfile entries whose folder was deleted by
  hand are cleaned up too. Only a folder directly inside the skills
  directory containing a `SKILL.md` is deleted — paths, symlinks, and
  unrelated folders are refused, while a broken skill can still be
  removed. Library API: `remove_skill`, `forget_install`.
- `skillpack validate PATH [PATH...] [--strict] [--json]` — validate
  a whole library in one call with a `n/m skills valid` summary.
  `--strict` promotes warnings (unknown frontmatter fields, TODO or
  over-long descriptions, non-portable names, empty body) to
  failures, so CI can hold skills to the full standard; `--json`
  emits one object per path (name, ok, errors, warnings, version,
  author) for tooling. Single-path output is unchanged apart from
  the path prefix on WARN/FAIL lines.

## [0.9.0] - 2026-12-15

### Added

- `skillpack search <words>` — search what is already within reach,
  offline: the skills installed in your skills directory plus a local
  registry index (JSON list of name/description, optional
  source/version/author/tags; default
  `~/.config/skillpack/registry.json`, `$SKILLPACK_REGISTRY`
  overrides, `--index FILE` names one explicitly). Every word must
  match (name, tags, or description); name matches rank above tag
  matches above description matches; installed skills are marked,
  shadow index entries of the same name, and index results print the
  exact `skillpack install …` line. `--json`, `--limit`,
  `--directory`. A missing default index is fine; a missing or
  malformed explicitly named index fails loudly.
- `skillpack registry build <directory> [--source-prefix PREFIX]
  [-o FILE]` — build a registry index from a folder of skills.
  With `--source-prefix github:owner/repo/skills`, sources are
  recorded installably for other people; invalid skills refuse the
  build instead of being silently dropped. Library API: `search`,
  `load_index`, `build_index`, `write_index`, `registry_path`,
  `RegistryEntry`.

## [0.8.0] - 2026-12-15

### Added

- `skillpack completion bash|zsh|fish` — print a shell completion
  script generated by introspecting the CLI's own argument parser, so
  completions stay in sync automatically as commands and options are
  added. Subcommands complete in first position (with help text in zsh
  and fish), each subcommand's options complete after it, arguments
  with fixed choices complete those choices, and file/directory
  arguments fall back to filename completion (`compgen -f` in bash,
  `_files` in zsh). Install: `eval "$(skillpack completion bash)"` in
  `~/.bashrc`; for zsh, save as `_skillpack` on `$fpath` before
  `compinit`; for fish, save under `~/.config/fish/completions/`.
  Library API: `generate_completion`, `SUPPORTED_SHELLS`.

## [0.7.0] - 2026-12-15

### Added

- Config file for the default skills directory:
  `~/.config/skillpack/config.toml` with `skills_dir = "~/my-skills"`.
  `skillpack config` shows the effective directory and where it came
  from (`--json` for machines); `skillpack config --set-skills-dir PATH`
  writes it, preserving other lines. Resolution order:
  `$SKILLPACK_SKILLS_DIR`, then the config file
  (`$SKILLPACK_CONFIG` / `$XDG_CONFIG_HOME` honoured), then
  `~/.config/skills`. `~` and `$VAR` in the value expand; unknown keys
  are ignored; a malformed `skills_dir` fails loudly instead of silently
  installing into the wrong directory. Library API: `load_config`,
  `default_skills_dir`, `set_skills_dir`, `config_path`, `Config`.

### Changed

- `install`, `update`, and `doctor` now default to the configured skills
  directory, and `list`'s directory argument is optional for the same
  reason. Passing a directory explicitly still wins, as before.

## [0.6.0] - 2026-12-14

### Added

- `skillpack init <path> --from <skill>` — scaffold a new skill by copying
  one that already works: supporting files come along, caches
  (`__pycache__`, `*.pyc`, `.DS_Store`, VCS dirs) do not, the frontmatter
  `name` is rewritten to the new folder, and a declared `version` resets
  to `0.1.0`. Refuses an invalid source skill. Library API:
  `init_skill(..., from_skill=...)`.

### Changed

- `validate` quality warnings: non-portable names (not lowercase
  letters/digits/single hyphens), descriptions still containing `TODO`,
  descriptions over 280 characters, and ALL-CAPS descriptions warn without
  failing validation.

## [0.5.0] - 2026-12-14

### Added

- `skillpack inspect <archive> [--json]` — see exactly what a
  `.skillpack.zip` contains before installing it: skill name, version,
  author, description, every file with its size, and the archive's
  SHA-256. Validates the archive shape (safe paths, one top-level folder,
  parseable `SKILL.md` whose name matches) without touching disk.
  Library API: `inspect_archive`, `ArchiveInfo`, `archive_sha256`.
- `skillpack pack` now prints the archive's SHA-256 for sharing.

### Changed

- `pack` is reproducible: entries are sorted, timestamps fixed to the zip
  epoch, permissions fixed, and caches (`__pycache__`, `*.pyc`,
  `.DS_Store`, VCS dirs) are excluded — the same skill folder always
  packs to byte-identical output, so checksums actually verify.

## [0.4.0] - 2026-12-14

### Added

- Install lockfile: every `skillpack install` records the skill's exact
  source (local path, archive, or `github:` spec) and declared version in
  `<skills-dir>/.skillpack-lock.json` (atomic write; a corrupt lockfile is
  an error, never silently wiped).
- `skillpack update [name] [--target DIR]` — re-install one recorded skill
  or all of them from their lockfile sources, refreshing recorded versions.
- `skillpack list --json` — machine-readable listing including version,
  author, and recorded install source.
- `doctor` no longer flags the lockfile as a stray file.
  Library API: `read_lock`, `record_install`, `LockEntry`, `LOCK_FILENAME`.

## [0.3.0] - 2026-12-14

### Added

- `skillpack doctor [directory]` — health-check a whole skills directory:
  invalid skills, duplicate names, identical descriptions (unroutable),
  unfinished scaffold TODOs, stray files, broken symlinks, and a missing
  or empty directory, with a summary line and CI-friendly exit codes.
  `--json` for a machine-readable report, `--strict` to fail on warnings.
  Library API: `doctor`, `DoctorReport`, `DoctorIssue`.
- Optional frontmatter fields `version` (MAJOR.MINOR.PATCH) and `author`,
  exposed on `ValidationResult` and shown by `doctor`. `validate` now
  warns on unknown frontmatter fields and malformed versions instead of
  silently ignoring typos.

## [0.2.0] - 2026-12-13

### Added

- `skillpack find <keyword>` — search GitHub for skill packs (repository
  search over name, description, and topics, sorted by stars), printing a
  ready-to-run install command for each result. Optional `GITHUB_TOKEN`
  raises the API rate limit.
- `skillpack install github:owner/repo[/path][@ref]` — install a skill
  straight from GitHub: downloads the repo tarball, locates the skill
  (repo root, a named subfolder, or the single skill in a library repo;
  several skills means it lists the choices instead of guessing),
  validates it like a local install, and refuses unsafe archive entries.
- Library API: `find_skills`, `install_from_github`, `parse_github_source`,
  `GitHubSource`, `RepoResult`.

## [0.1.2] - 2026-12-13

### Changed

- Renamed the `senior-editor` example skill to `streaming-editor` and rebuilt
  it around concrete streaming-platform standards: measured loudness specs
  (online and dialogue-gated delivery grade), caption character/reading-speed
  limits, J/L-cut invisible editing, and a pass/fail QC pass. Ships with
  `edit-decision-template.md` and `qc-checklist.md` working files. The
  filmmaking skills are model-agnostic — compatible with any AI model that
  can read instructions (GPT/Astra, Claude, Gemini, open models).

## [0.1.1] - 2026-12-13

### Added

- Three filmmaking example skills for AI video creators:
  `hollywood-character` (believable character performance),
  `continuity-supervisor` (subject, light, environment, and motion continuity
  across generated clips), and `senior-editor` (pacing, sound effects, music
  editing, and final QC).

## [0.1.0] - 2026-12-13

### Added

- `skillpack init` — scaffold a new skill folder with a `SKILL.md` template.
- `skillpack validate` — check a skill folder: `SKILL.md` present, frontmatter
  parses, `name` matches the folder name, `description` is present and
  non-trivial, and relative file references in the markdown are not broken.
- `skillpack list` — list skills in a directory with their descriptions.
- `skillpack install` — copy a skill folder (or a `.skillpack.zip` archive)
  into a target skills directory; refuses to overwrite without `--force`.
- `skillpack pack` — zip a skill folder into a `.skillpack.zip` archive.
- Two example skills in `examples/`: `video-captions` and `pr-description`.
