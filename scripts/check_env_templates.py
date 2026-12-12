#!/usr/bin/env python3
"""Block commits that put real credentials into a committed .env template.

The repo ships .env.public as a blank template. Every key in it must stay
empty, except the handful of non-secret defaults listed in ALLOWED_DEFAULTS.
A shell template such as env.example.sh, which scripts source, gives its keys
defaults: there a secret key passes only in one of the empty forms and no word
may look like a credential, except the reviewed public words listed in
ALLOWED_SHELL_WORDS. Any other env file is private and is blocked by its name,
whatever its size.
This hook reads the *staged* blob rather than the working tree, so it sees
exactly what is about to be committed.

Usage:
    check_env_templates.py [FILE ...]

With no arguments it inspects every staged file itself. pre-commit passes
the matching filenames as arguments; the .githooks fallback does not.

Exit code 0 = clean, 1 = a value was found, 2 = the hook itself failed.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys

# --------------------------------------------------------------------------
# Policy
# --------------------------------------------------------------------------

# Filenames that are meant to live in the repo as blank templates.
TEMPLATE_NAMES = {
    ".env.public",
    ".env.example",
    ".env.sample",
    ".env.template",
    "env.example",
}

# Shell templates: sourced by scripts, they give their keys defaults, so instead
# of the key rules of check_template a secret key must ship empty and every word
# of the text, comments included, is held against SECRET_VALUE_SHAPES, base64
# text and a password in a URL, except the words of ALLOWED_SHELL_WORDS.
SHELL_TEMPLATE_NAMES = {name + ".sh" for name in TEMPLATE_NAMES}

# A variable name (after $, ${ or export, or before = at the start of a word)
# is no value, and a long one looks like a token, so it is matched apart from
# the words, which are runs of the characters of the credential shapes. A name
# after export or before = that is itself shaped like a credential (see
# looks_like_a_value) is still checked: a padded base64 token ends in =.
SHELL_TOKEN_RE = re.compile(
    r"(?<=\$)\{?[A-Za-z_][A-Za-z0-9_]*"
    r"|(?<=export )(?P<exported>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?<![^\s;&|({])(?P<assigned>[A-Za-z_][A-Za-z0-9_]*)(?==)"
    r"|(?P<word>[A-Za-z0-9_.-]+)"
)

# An assignment NAME=, NAME+= or NAME[i]= wherever a name can start: also
# after a quote, inside $(...) or `...`, after the ")" of a case pattern, inside
# the value of another assignment or a list (SBATCH_EXPORT=ALL,NAME=v,
# OPTS=a:NAME=v), glued to a short option (docker run -eNAME=v), and with white
# space around the = (NAME = v), which hands NAME a value as well.
SHELL_ASSIGNMENT_RE = re.compile(
    r"(?:(?<![^\s;&|(){\"'`,:=])|(?<=-[A-Za-z]))(?<!\$\{)"
    r"(?P<key>[A-Za-z_][A-Za-z0-9_]*)(?:\[[^\]]*\])?(?P<spaced>[ \t]*)\+?="
)
# The check of a secret key fails closed: what follows its = passes only in one
# of the empty forms, nothing, a pair of quotes with nothing or white space
# between them, or the key's own ${NAME:-} (or -, :=, =) with such an empty
# word, bare or in double quotes, and the word ends right there: at white
# space, at ; & | ) < > or at the end of the line. A name right after a quote
# (export "NAME=") stands inside that quote, so the quote must close the empty
# value and the word must end after it; inside `...` the value may also end at
# the closing backtick. Anything else is a value, an unclosed quote, a value on
# the next line and a backtick substitution included.
SHELL_EMPTY_WORD = r"(?:\"\s*\"|'\s*')?"
SHELL_OWN_EMPTY_DEFAULT = rf"\$\{{(?P<own>[A-Za-z_][A-Za-z0-9_]*):?[-=]{SHELL_EMPTY_WORD}\}}"
SHELL_EMPTY_VALUE = rf"(?:{SHELL_EMPTY_WORD}|(?P<quote>\"?){SHELL_OWN_EMPTY_DEFAULT}(?P=quote))"
SHELL_WORD_END = r"(?=[\s;&|)<>]|$)"
SHELL_EMPTY_VALUE_RES = {
    "": re.compile(SHELL_EMPTY_VALUE + SHELL_WORD_END),
    '"': re.compile(rf"(?:\s*|{SHELL_OWN_EMPTY_DEFAULT})\"{SHELL_WORD_END}"),
    "'": re.compile(rf"\s*'{SHELL_WORD_END}"),
    "`": re.compile(rf"{SHELL_EMPTY_VALUE}(?:`|{SHELL_WORD_END})"),
}
# The value as written on its line, for the length that the report prints: an
# unclosed quote or substitution runs to the end of the line. In
# NAME=${NAME:-default} (or -, :=, =) the default is the value the template ships.
SHELL_WORD_RE = re.compile(
    r"""(?:"(?:\\.|[^"\\])*"?|'[^']*'?|`[^`]*`?|\$\([^)]*\)?|\$\{[^}]*\}?|\([^)]*\)?|\\.?|[^\s;&|()<>"'`\\])*"""
)
SHELL_DEFAULT_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?[-=](.*)\}")
# Wherever it stands, ${NAME:-word}, ${NAME-word}, ${NAME:=word} or ${NAME=word}
# gives NAME the value word (the = forms assign it, the - forms ship it as the
# fallback); :? and :+ give it none.
SHELL_EXPANSION_DEFAULT_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?[-=]([^}]*)\}")

# Anything else matching this pattern is a private env file and must never
# be committed at all: env or .env, a name that starts with env. or .env., a
# name that ends in .env (prod.env), and the .envrc of direnv.
ENV_FILE_RE = re.compile(r"(^|/)\.?env(\.|$)|\.env$|(^|/)\.envrc$")

# A Python module named env.py is source code, not an env file.
CODE_SUFFIXES = (".py",)

# Keys allowed to carry a value in a committed template, and the exact shape
# that value may take. Add a key here only when the value is a public,
# non-secret default such as a documented service endpoint.
ALLOWED_DEFAULTS = {
    # Public service endpoints.
    "WATSONX_URL": re.compile(r"^https://[a-z0-9.-]+\.cloud\.ibm\.com/?$"),
    "TOKENROUTER_BASE_URL": re.compile(r"^https://api\.tokenrouter\.com/v1/?$"),
    # Local-only CouchDB defaults. Loopback hosts only, never a remote host.
    "COUCHDB_URL": re.compile(r"^https?://(localhost|127\.0\.0\.1)(:[0-9]{2,5})?/?$"),
    "COUCHDB_USERNAME": re.compile(r"^admin$"),
    # Non-secret identifiers: database names and the runner image tag.
    "IOT_DBNAME": re.compile(r"^[a-z0-9_-]{1,40}$"),
    "WO_DBNAME": re.compile(r"^[a-z0-9_-]{1,40}$"),
    "FAILURE_CODE_DBNAME": re.compile(r"^[a-z0-9_-]{1,40}$"),
    "STIRRUP_CODE_IMAGE": re.compile(r"^[a-z0-9._/-]{1,60}(:[a-zA-Z0-9._-]{1,40})?$"),
}

# Words of a shell template that the word check would read as a credential and
# that are public, each reviewed: a public model id (the part after the slash),
# the project name and a folder name of this repository. Add a word here only
# when it is public. A secret key ships empty whatever its value, so no word
# here lets a secret key carry one.
ALLOWED_SHELL_WORDS = {
    "Mistral-Small-24B-Instruct-2501",
    "causal-diagnosis-development",
    "Causal_Diagnosis_Environment",
}

# Key names that must ALWAYS be empty, even if someone adds them to
# ALLOWED_DEFAULTS by mistake. Matching is on the final underscore-separated
# component so that TOKENROUTER_BASE_URL is not mistaken for a token.
SECRET_TERMINALS = {
    "KEY", "APIKEY", "KEYS", "SECRET", "SECRETS", "TOKEN", "PASSWORD",
    "PASSWD", "PASS", "PASSPHRASE", "CREDENTIAL", "CREDENTIALS", "PAT", "AUTH",
}

# A trailing _ID is a secret only after one of these.
SECRET_ID_PREFIXES = {
    "PROJECT", "SPACE", "ACCOUNT", "CLIENT", "TENANT", "ORG", "DEPLOYMENT",
    "SUBSCRIPTION", "INSTANCE",
}

# A trailing component that names a part of a secret, after one of
# SECRET_TERMINALS: AWS_ACCESS_KEY_ID, SECRET_KEY_BASE.
SECRET_PART_SUFFIXES = {"ID", "BASE"}

LONG_OPAQUE = "a long opaque token"
BASE64_TEXT = "base64 text"
URL_PASSWORD = "a password in a URL"

# Base64 text with "/" or "+", which mixes upper and lower case and digits as a
# path, made of words, seldom does.
BASE64_TEXT_RE = re.compile(
    r"^(?=[^+/]*[+/])(?=[^A-Z]*[A-Z])(?=[^a-z]*[a-z])(?=[^0-9]*[0-9])[A-Za-z0-9+/]{24,}={0,2}$"
)

# Value shapes that look like a credential wherever they appear.
SECRET_VALUE_SHAPES = [
    (re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
                r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"), "a UUID (project / space id)"),
    (re.compile(r"^sk-[A-Za-z0-9_\-]{16,}$"), "an OpenAI-style secret key"),
    (re.compile(r"^(ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{16,}$"), "a GitHub token"),
    (re.compile(r"^xox[abprs]-[A-Za-z0-9-]{10,}$"), "a Slack token"),
    (re.compile(r"^AKIA[0-9A-Z]{16}$"), "an AWS access key id"),
    (re.compile(r"^ey[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\."), "a JWT"),
    (re.compile(r"^[A-Za-z0-9_\-]{24,}$"), LONG_OPAQUE),
]

# A password in the user part of a URL, scheme://user:password@host, and a
# reference to a variable, which is no value of the template.
URL_PASSWORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:]*:(?P<password>[^\s/@]+)@")
SHELL_REFERENCE_RE = re.compile(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?")
# A run of the characters of base64 text, its padding included.
BASE64_RUN_RE = re.compile(r"[A-Za-z0-9+/]+=*")

# The kinds of env file, each with its own check and its own advice.
TEMPLATE = "template"
SHELL_TEMPLATE = "shell template"
PRIVATE_ENV = "private env file"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def git(*args: str) -> str:
    result = subprocess.run(
        ("git",) + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or " ".join(args))
    return result.stdout


def staged_paths() -> list[str]:
    out = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    return [p for p in out.split("\0") if p]


def staged_blob(path: str) -> str | None:
    """Return the staged content of path, or None if it is not staged."""
    try:
        raw = subprocess.run(
            ["git", "show", f":{path}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
        ).stdout
    except subprocess.CalledProcessError:
        return None
    return raw.decode("utf-8", errors="replace")


def mask(value: str) -> str:
    """The length of a value and no character of it: the key name and the line
    number locate the finding."""
    return f"{len(value)} character" + ("" if len(value) == 1 else "s")


def unquoted(word: str) -> str:
    """Drop one pair of quotes around a whole word."""
    if len(word) >= 2 and word[0] == word[-1] and word[0] in {'"', "'"}:
        return word[1:-1]
    return word


def strip_inline_comment(value: str) -> str:
    """Drop a trailing ' # comment' but keep '#' inside a quoted value."""
    if value[:1] in {'"', "'"}:
        quote = value[0]
        end = value.find(quote, 1)
        if end != -1:
            return value[1:end]
    return re.split(r"\s+#", value, maxsplit=1)[0].strip()


def is_secret_key(key: str) -> bool:
    parts = key.upper().split("_")
    last = parts[-1]
    if last in SECRET_TERMINALS:
        return True
    if len(parts) >= 2 and last in SECRET_PART_SUFFIXES and parts[-2] in SECRET_TERMINALS:
        return True
    if last == "ID" and len(parts) >= 2 and parts[-2] in SECRET_ID_PREFIXES:
        return True
    return False


def classify(value: str) -> str | None:
    for pattern, label in SECRET_VALUE_SHAPES:
        if pattern.match(value):
            return label
    return None


def shape_of_word(word: str) -> str | None:
    """The credential shape of a word of a shell template, or of a part of it
    between dots (<credential>.git, prefix.<credential>), unless the word or the
    part is one of the reviewed public words."""
    if word in ALLOWED_SHELL_WORDS:
        return None
    for part in (word, *word.split(".")):
        shape = None if part in ALLOWED_SHELL_WORDS else classify(part)
        if shape:
            return shape
    return None


def looks_like_a_value(name: str) -> bool:
    """A name in the place of a shell variable is a value when it has a
    credential shape of its own, or is a long opaque run that a shell variable
    name is not: one that mixes upper and lower case, as a base64 token does, or
    one without a "_", since a long variable name joins its words with "_"."""
    shape = shape_of_word(name)
    if shape is None:
        return False
    return shape != LONG_OPAQUE or "_" not in name or (name.lower() != name and name.upper() != name)


def ships_empty(key: str, opener: str, rest: str) -> bool:
    """Whether what follows the = of key, rest, is one of the empty forms; opener
    is the character right before the name."""
    empty = SHELL_EMPTY_VALUE_RES.get(opener, SHELL_EMPTY_VALUE_RES[""]).match(rest)
    return empty is not None and empty.groupdict().get("own") in (None, key)


def shipped_value(key: str, word: str) -> str:
    """The value that the word after the = of key ships: the default of
    ${key:-default}, without one pair of quotes."""
    default = SHELL_DEFAULT_RE.fullmatch(unquoted(word))
    return unquoted(default.group(2) if default and default.group(1) == key else word)


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------

def check_template(path: str, content: str) -> list[str]:
    problems: list[str] = []

    for lineno, raw in enumerate(content.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue

        key, _, rest = line.partition("=")
        key = key.strip()
        value = strip_inline_comment(rest.strip()).strip().strip("\"'")

        if not value:
            continue

        shape = classify(value)

        if is_secret_key(key):
            problems.append(
                f"  {path}:{lineno}  {key} has a value ({mask(value)}). "
                f"Secret keys must ship empty."
            )
            continue

        allowed = ALLOWED_DEFAULTS.get(key)
        if allowed and allowed.match(value):
            if shape:
                problems.append(
                    f"  {path}:{lineno}  {key} is an allowed default but its value "
                    f"looks like {shape}: {mask(value)}"
                )
            continue

        if allowed:
            problems.append(
                f"  {path}:{lineno}  {key} carries a value that does not match its "
                f"approved default shape: {mask(value)}"
            )
            continue

        detail = f" and looks like {shape}" if shape else ""
        problems.append(
            f"  {path}:{lineno}  {key} has a value ({mask(value)}){detail}. "
            f"Leave it empty, or add it to ALLOWED_DEFAULTS if it is a public default."
        )

    return problems


def check_shell_template(path: str, content: str) -> list[str]:
    problems: list[str] = []

    for lineno, raw in enumerate(content.splitlines(), start=1):
        # one report per key and line, so NAME=${NAME:-x} is not counted twice
        values: dict[str, str] = {}
        for match in SHELL_ASSIGNMENT_RE.finditer(raw):
            key = match.group("key")
            rest = raw[match.end():]
            if match.group("spaced"):
                rest = rest.lstrip()
            opener = raw[match.start() - 1:match.start()]
            if is_secret_key(key) and not ships_empty(key, opener, rest):
                values.setdefault(key, shipped_value(key, SHELL_WORD_RE.match(rest).group()))
        for key, word in SHELL_EXPANSION_DEFAULT_RE.findall(raw):
            if is_secret_key(key) and not re.fullmatch(SHELL_EMPTY_WORD, word):
                values.setdefault(key, unquoted(word))
        for key, value in values.items():
            problems.append(
                f"  {path}:{lineno}  {key} has a value ({mask(value)}). "
                f"Secret keys must ship empty."
            )

        # Each stretch of the line is reported once, by the first of these that
        # finds a credential in it: a word, base64 text, a password in a URL.
        found: list[tuple[int, int, str, str]] = []
        for match in SHELL_TOKEN_RE.finditer(raw):
            name = match.group("exported") or match.group("assigned") or ""
            # "-" and "." at the ends belong to the shell (":-", "--flag") or
            # the prose of a comment, not to the value.
            word = (match.group("word") or (name if looks_like_a_value(name) else "")).strip("-.")
            found.append((match.start(), match.end(), shape_of_word(word) or "", word))
        for match in BASE64_RUN_RE.finditer(raw):
            run = match.group()
            shape = BASE64_TEXT if BASE64_TEXT_RE.match(run) and run not in ALLOWED_SHELL_WORDS else ""
            found.append((match.start(), match.end(), shape, run))
        for match in URL_PASSWORD_RE.finditer(raw):
            password = match.group("password")
            shape = "" if SHELL_REFERENCE_RE.fullmatch(password) else URL_PASSWORD
            found.append((match.start("password"), match.end("password"), shape, password))
        reported: list[tuple[int, int]] = []
        for start, end, shape, value in found:
            if shape and not any(start < stop and begin < end for begin, stop in reported):
                reported.append((start, end))
                problems.append(
                    f"  {path}:{lineno}  a value looks like {shape}: {mask(value)}"
                )

    return problems


def check_private_env(path: str) -> list[str]:
    return [
        f"  {path}  is a private env file. Add it to .gitignore and keep secrets "
        f"out of the repo."
    ]


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def private_copy(path: str) -> str:
    """The private env file beside a template that takes its real values: .env
    for .env.public, env.sh for env.example.sh."""
    head, base = os.path.split(path)
    suffix = ".sh" if base in SHELL_TEMPLATE_NAMES else ""
    return os.path.join(head, base[:len(base) - len(suffix)].rsplit(".", 1)[0] + suffix)


def advice(path: str, kind: str) -> list[str]:
    """The steps of the report for one blocked file, each true for its kind."""
    quoted = shlex.quote(path)
    if kind == PRIVATE_ENV:
        return [
            f"Take {path} out of the commit and keep your copy:  git rm --cached {quoted}",
            "and add it to .gitignore, since this hook blocks every commit of it.",
        ]
    steps = [
        f"Blank the values of {path}:  git restore --staged {quoted} && git checkout -- {quoted}",
        (f"Put your real values in {private_copy(path)}, which this hook keeps out of every commit, "
         "not in the template."),
    ]
    if kind == TEMPLATE:
        steps.append("If the value of a key that is not secret-named is genuinely public, add the key with the "
                     "shape of its value to ALLOWED_DEFAULTS in scripts/check_env_templates.py.")
    else:
        steps.append("A secret key ships empty in any case. If a word that the check reads as a credential is "
                     "genuinely public, add it to ALLOWED_SHELL_WORDS in scripts/check_env_templates.py.")
    return steps


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    try:
        candidates = argv[1:] or staged_paths()
    except RuntimeError as exc:
        print(f"check_env_templates: git failed: {exc}", file=sys.stderr)
        return 2

    problems: list[str] = []
    blocked: dict[str, str] = {}

    for path in candidates:
        base = os.path.basename(path)
        if not ENV_FILE_RE.search("/" + path) or path.endswith(CODE_SUFFIXES):
            continue

        content = staged_blob(path)
        if content is None:
            continue

        if base in TEMPLATE_NAMES:
            kind, found = TEMPLATE, check_template(path, content)
        elif base in SHELL_TEMPLATE_NAMES:
            kind, found = SHELL_TEMPLATE, check_shell_template(path, content)
        else:
            kind, found = PRIVATE_ENV, check_private_env(path)
        problems.extend(found)
        if found:
            blocked[path] = kind

    if not problems:
        return 0

    report = ["", "BLOCKED: credentials found in a committed env file", "", *problems, "", "Fix it:",
              "  1. Rotate any key that was pasted in. Assume it is burned."]
    for number, (path, kind) in enumerate(blocked.items(), start=2):
        first, *others = advice(path, kind)
        report.append(f"  {number}. {first}")
        report.extend(f"     {line}" for line in others)
    print("\n".join(report) + "\n", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))