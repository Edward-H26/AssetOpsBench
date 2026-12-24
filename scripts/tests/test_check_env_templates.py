"""The env template hook, scripts/check_env_templates.py, on a shell template such as env.example.sh: the tracked template
passes, a secret key passes only in an empty form, a word shaped like a credential fails wherever it stands unless it is a
reviewed public word, a private env file still fails by its name whatever its size, the report prints the length of a value
and no character of it and gives advice true for the kind of file it blocked, and .env.public keeps its rules. Every fake
credential is built at run time, so that this file holds none."""
import importlib.util
import itertools
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "scripts" / "check_env_templates.py"
TEMPLATE = ROOT / "CausalDiagnosis" / "cluster_jobs" / "env.example.sh"
TEMPLATE_PATH = "CausalDiagnosis/cluster_jobs/env.example.sh"
_spec = importlib.util.spec_from_file_location("check_env_templates", HOOK)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)

# shorter than the long opaque token shape, so only its own shape can catch it
OPENAI_KEY = "sk" + "-" + "Zy9Xw8Vu7Ts6Rq5P"
GITHUB_TOKEN = "ghp" + "_" + "a1B2c3D4" * 5
AWS_KEY_ID = "AKIA" + "Q7RT2WX9" * 2
UUID = "-".join(["aaaa1111", "bbbb", "cccc", "dddd", "eeee2222ffff"])
JWT = ".".join(["ey" + "Jh" * 8, "ey" + "Jz" * 8, "s1" * 8])
OPAQUE = "Q9" * 14
# mixed case, as a base64 token is, so it cannot be a shell variable name
PADDED = "Zy9Xw8Vu7Ts6Rq5P" + "abcdEFgh"
# lower-case letters and digits as long as a hex digest, with no "_" as a long variable name has
LOWER = "q9" * 16
# base64 text whose parts between "/" and "+" are each shorter than the long opaque token shape
BASE64 = "Zy9Xw8Vu7T" + "/" + "s6Rq5P+abc" + "/" + "dEFgh01234" + "=="
KEY_NAME = "WATSONX" + "_APIKEY"
SECRET_NAMES = ["API" + "_KEY", "HF" + "_TOKEN", "COUCHDB" + "_PASSWORD"]
PRIVATE_PATH = "CausalDiagnosis/cluster_jobs/env.sh"


def problems_of(text):
    return hook.check_shell_template("env.example.sh", text)


def staged_run(repo, files):
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "-f", *files], check=True)
    return subprocess.run([sys.executable, str(HOOK)], cwd=repo, capture_output=True, text=True)


def test_the_tracked_shell_template_passes():
    assert problems_of(TEMPLATE.read_text(encoding="utf-8")) == []


def test_variable_names_are_no_values():
    assert problems_of("WANDB_PROJECT_DEVELOPMENT=${WANDB_PROJECT_DEVELOPMENT:-dev}\n"
                       'export JUDGE_ALONE_SGLANG_EXTRA; [ -z "$JUDGE_ALONE_SGLANG_EXTRA" ]\n'
                       "export WANDB_PROJECT_DEVELOPMENT\nlong_lower_case_variable_name=1\n") == []


EMPTY_FORMS = ["{0}=${{{0}:-}}", "{0}=", '{0}=""', '{0}="${{{0}:-}}"', '[ -z "${0}" ] || export {0}', ': "${{{0}:=}}"',
               "OTHER=${{{0}:-}}", 'export "{0}="', 'x="$({0}= cmd)"', "{0}=''", '{0}=" "', "case $x in a){0}=;; esac",
               "SBATCH_EXPORT=ALL,{0}=", "docker run -e{0}= image", '{0} = ""']


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_a_secret_key_that_ships_empty_passes(name):
    assert problems_of("".join(form.format(name) + "\n" for form in EMPTY_FORMS)) == []


@pytest.mark.parametrize("line", ["{0}=${{{0}:-hunter2}}", "{0}=hunter2hunter2", "{0}=${{{0}-local}}", "export {0}=local",
                                  "if true; then {0}='local'; fi", ': "${{{0}:=hunter2}}"', ": ${{{0}=hunter2}}", "{0}+=hunter2",
                                  'export "{0}=hunter2"', 'x="$({0}=hunter2 cmd)"', "x=`{0}=hunter2 cmd`", "{0}[0]=hunter2",
                                  "OTHER=${{{0}:-hunter2}}", 'echo "key: ${{{0}-hunter2}}"'])
@pytest.mark.parametrize("name", SECRET_NAMES)
def test_a_secret_key_with_a_value_fails(line, name):
    problems = problems_of(line.format(name) + "\n")
    assert len(problems) == 1 and "Secret keys must ship empty" in problems[0] and "local" not in problems[0] \
        and "hunter2" not in problems[0]


# Where a secret key can stand, how its value can be written and the character the value opens with: every combination
# gives the key a value, the four forms that hand a key on (a Slurm export list, a list after a colon, a short option and
# white space around the =) included. A bare value escapes an opening character that would end it.
PLACES = ["{0}={1}", "case $x in a){0}={1};; esac", "case $x in a) {0}={1};; esac", "SBATCH_EXPORT=ALL,{0}={1}",
          "OPTS=a:{0}={1}", "docker run -e{0}={1} image", "{0} = {1}"]
VALUE_FORMS = ["{bare}", '"{plain}"', "'{plain}'", '"\n{plain}"', '$(echo "{plain}")', '`echo "{plain}"`',
               '"`echo {bare}`"']
OPENINGS = ["x", " ", "\t", ";", "&", "|", ")"]


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_a_secret_key_with_a_value_fails_in_every_form(name):
    missed = []
    for place, form, opening in itertools.product(PLACES, VALUE_FORMS, OPENINGS):
        bare = (opening if opening.isalnum() else "\\" + opening) + "hunter2"
        line = place.format(name, form.format(bare=bare, plain=opening + "hunter2"))
        problems = problems_of(line + "\n")
        if not (len(problems) == 1 and "Secret keys must ship empty" in problems[0] and name in problems[0]
                and "hunter2" not in problems[0]):
            missed.append(line)
    assert missed == []


@pytest.mark.parametrize("line", [
    "MODEL=${MODEL:-%s}",
    "AGENT_DTYPE=${AGENT_DTYPE-%s}",
    "export WANDB_ENTITY=%s",
    'SGLANG_EXTRA=${SGLANG_EXTRA:-"--api-key %s"}',
    "SGLANG_EXTRA=--api-key=%s",
    "FORK_URL=${FORK_URL:-https://github.com/%s/fork.git}",
    "# the key of the remote route: %s.",
    'WANDB_ENTITY="%s="',
])
@pytest.mark.parametrize("credential", [OPENAI_KEY, GITHUB_TOKEN, AWS_KEY_ID, UUID, JWT, OPAQUE])
def test_a_credential_fails_wherever_it_stands(line, credential):
    problems = problems_of(line % credential + "\n")
    assert len(problems) == 1 and credential not in problems[0]


@pytest.mark.parametrize("line", ["# the key of the remote route: %s=", "WANDB_ENTITY=team %s==", "export %s="])
@pytest.mark.parametrize("credential", [PADDED, GITHUB_TOKEN, AWS_KEY_ID])
def test_a_credential_in_the_place_of_a_name_fails(line, credential):
    problems = problems_of(line % credential + "\n")
    assert len(problems) == 1 and credential not in problems[0]


# A run of upper-case letters and digits before "=", a run of lower-case letters and digits before "=" or after export,
# a credential joined to other characters by a dot, base64 text with "/" and "+", and a password in the user part of a
# URL that is the default of a key that is not secret-named.
@pytest.mark.parametrize("line, credential", [
    ("# the key of the remote route: %s=", OPAQUE),
    ("export %s=", OPAQUE),
    ("%s=1", LOWER),
    ("export %s", LOWER),
    ("FORK_URL=${FORK_URL:-https://github.com/team/%s.git}", GITHUB_TOKEN),
    ("# the route: prefix.%s", GITHUB_TOKEN),
    ("# the route: %s.suffix", OPAQUE),
    ("WANDB_ENTITY=%s", BASE64),
    ("# the key of the remote route: %s", BASE64),
    ("COUCHDB_URL=${COUCHDB_URL:-http://admin" + ":%s@" + "localhost:5984}", "hunter2"),
    ("COUCHDB_URL=${COUCHDB_URL:-http://admin" + ":%s@" + "localhost:5984}", "hunter2!"),
])
def test_a_credential_in_a_residual_form_fails(line, credential):
    problems = problems_of(line % credential + "\n")
    assert len(problems) == 1 and credential not in problems[0]


def test_a_reviewed_public_word_passes_and_another_word_of_its_shape_fails():
    for word in sorted(hook.ALLOWED_SHELL_WORDS):
        assert problems_of(f"MODEL=${{MODEL:-org/{word}}}  # the folder {word}\n") == []
        assert len(problems_of(f"MODEL=${{MODEL:-org/{word}0}}\n")) == 1


@pytest.mark.parametrize("name", ["SECRET" + "_KEY_BASE", "PASS" + "PHRASE", "AWS_ACCESS" + "_KEY_ID"])
def test_more_names_of_secrets_must_ship_empty(name):
    problems = problems_of(f"{name}=hunter2\n")
    assert len(problems) == 1 and "Secret keys must ship empty" in problems[0] and name in problems[0]


def test_the_hook_checks_the_staged_shell_template(tmp_path):
    template = TEMPLATE.read_text(encoding="utf-8")
    assert staged_run(tmp_path / "clean", {TEMPLATE_PATH: template}).returncode == 0
    planted = staged_run(tmp_path / "planted", {TEMPLATE_PATH: template + f"WANDB_ENTITY=${{WANDB_ENTITY:-{GITHUB_TOKEN}}}\n"})
    assert planted.returncode == 1 and "a GitHub token" in planted.stderr and GITHUB_TOKEN not in planted.stderr


# Two values of one length with no character in common give the same report, so the report holds no character of either.
@pytest.mark.parametrize("check, path", [(hook.check_shell_template, TEMPLATE_PATH), (hook.check_template, ".env.public")])
@pytest.mark.parametrize("name", SECRET_NAMES)
def test_the_report_of_a_value_prints_its_length_and_no_character_of_it(check, path, name):
    reports = [check(path, f"{name}={value}\n") for value in ("abcdefghi", "jklmnopqr")]
    assert reports[0] == reports[1] and len(reports[0]) == 1 and name in reports[0][0] and "9 characters" in reports[0][0]


def test_the_report_of_a_credential_prints_its_length_and_no_character_of_it():
    other = "ghp" + "_" + "Z9y8X7w6" * 5
    reports = [problems_of(f"WANDB_ENTITY={credential}\n") for credential in (GITHUB_TOKEN, other)]
    assert reports[0] == reports[1] and len(reports[0]) == 1 and f"{len(GITHUB_TOKEN)} characters" in reports[0][0]


# What the advice of the report names: each table, each command and each file it may name.
MARKERS = ["ALLOWED_SHELL_WORDS", "ALLOWED_DEFAULTS", "git restore --staged", "git rm --cached", TEMPLATE_PATH, ".env.public"]


@pytest.mark.parametrize("path, text, named", [
    (TEMPLATE_PATH, f"WANDB_ENTITY={GITHUB_TOKEN}\n", {"ALLOWED_SHELL_WORDS", "git restore --staged", TEMPLATE_PATH}),
    (".env.public", f"{KEY_NAME}=local\n", {"ALLOWED_DEFAULTS", "git restore --staged", ".env.public"}),
    (PRIVATE_PATH, "ROOT=/scratch/someone\n", {"git rm --cached"}),
])
def test_the_report_names_the_blocked_file_and_only_advice_true_for_its_kind(tmp_path, path, text, named):
    run = staged_run(tmp_path, {path: text})
    advice = run.stderr.partition("Fix it:")[2]
    assert run.returncode == 1 and path in advice and {marker for marker in MARKERS if marker in advice} == named


def test_a_python_module_named_env_is_code(tmp_path):
    assert staged_run(tmp_path, {"CausalDiagnosis/environment/env.py": "ROOT = 'not an env file'\n"}).returncode == 0


def test_a_private_env_file_still_fails(tmp_path):
    run = staged_run(tmp_path, {"CausalDiagnosis/cluster_jobs/env.sh": "ROOT=/scratch/someone\n"})
    assert run.returncode == 1 and "is a private env file" in run.stderr


@pytest.mark.parametrize("path", ["prod.env", "envs/prod.env", ".envrc"])
def test_an_env_file_by_another_name_is_private(tmp_path, path):
    run = staged_run(tmp_path, {path: "ROOT=/scratch/someone\n"})
    assert run.returncode == 1 and f"{path}  is a private env file" in run.stderr


# A file of 1 MiB of blank lines before the text, above any size limit a reader might set.
@pytest.mark.parametrize("path, text, finding", [(PRIVATE_PATH, "ROOT=/scratch/someone\n", "is a private env file"),
                                                 (TEMPLATE_PATH, f"WANDB_ENTITY={GITHUB_TOKEN}\n", "a GitHub token")])
def test_a_large_env_file_is_still_checked(tmp_path, path, text, finding):
    run = staged_run(tmp_path, {path: (" " * 1023 + "\n") * 1024 + text})
    assert run.returncode == 1 and finding in run.stderr


@pytest.mark.parametrize("text, code", [(f"{KEY_NAME}=\n", 0), (f"{KEY_NAME}=local\n", 1), ("COUCHDB_USERNAME=admin\n", 0),
                                        ("COUCHDB_USERNAME=root\n", 1)])
def test_env_public_keeps_its_rules(tmp_path, text, code):
    assert staged_run(tmp_path, {".env.public": text}).returncode == code
