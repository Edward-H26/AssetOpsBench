"""The one definition of a machine path: what the pages of the episode explorer shorten (data.shorten_paths), what the error log
of a server start holds shortened (CausalDiagnosis/agents/utils/mcp_sessions.py) and what check 1 of the publish check refuses
(CausalDiagnosis/experiments/run_verification/publish_check.py).

A machine path is two or more segments, each a run of characters other than whitespace, a double or single quote, a comma, a
semicolon, a closing round or square bracket, a slash, a backtick and the two angle brackets, whose first segment is a tilde or
follows a slash. It starts at the start of the text, after whitespace, a quote, an opening round or square bracket, an equals sign,
a comma, a backtick or an angle bracket, right after the scheme file://, or right after a newline, a tab or a carriage return as a
JSON string writes it, a backslash and the letter n, t or r, since the files of a run and the data of a page are JSON. So a URL
with a host, a unit such as m/s, a fraction such as 1/2 and a relative path are no machine path. The rule names no folder: a run
plays on one machine and is shown or published on another, so no list of home, temporary or cluster folders holds the folders of
every machine that plays a run.

shorten writes every machine path of a text as MARKER and its last segment, and the slashes that end a path, as after a folder, go
with it. The module imports no other module of the package, so each of its readers loads it alone.
"""
import re

# the characters other than a slash that end a segment, the characters of a segment, and the places where a machine path may start
END = r"\s\"',;)\]`<>"
SEGMENT = rf"[^{END}/]+"
MACHINE_PATH = re.compile(rf"(?:^|(?<=[\s\"'(\[=,`<>])|(?<=file://)|(?<=\\[ntr]))(?:~|/{SEGMENT})(?:/{SEGMENT})+")
ENDED = re.compile(MACHINE_PATH.pattern + rf"(?:/+(?=[{END}]|$))?")  # a machine path with the slashes that end it
MARKER = "\u2026/"  # the mark of a left-out part of a path, as the pages write it


def shorten(text):
    """The text with each machine path written as MARKER and its last segment, without the slashes that end it."""
    return ENDED.sub(lambda m: MARKER + m.group(0).rstrip("/").rsplit("/", 1)[-1], text)
