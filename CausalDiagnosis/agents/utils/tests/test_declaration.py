"""The joins of a declaration (agents/utils/declaration.py) and the load of the rows a declaration reads from the contract of the
rig: the tables that Declaration.table and Declaration.listed return share no mutable part with the listing or the rows of the
declaration, the role of a server overrides the role of a row in the listed table alone, and a contract file with a row that does
not fit is refused by name when it is read. Each check has a control that shows what it would see if its behavior were gone."""
import copy
import json
import re
from dataclasses import fields, replace

import pytest

from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.tests import fixture_declarations as fixtures
from CausalDiagnosis.agents.utils.declaration import Table, ToolRow
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import tool_contract

EDIT = "edited by the turn"
JOINS = ("table", "listed")
FIXTURES = ("rig", "aob", "aob_real_time", "port", "single")  # the names of fixtures.declarations()


def scribble(value):
    """Edit every mutable part of a value in place, nested parts included: each dict gains a key, each list an item."""
    if isinstance(value, dict):
        for part in list(value.values()):
            scribble(part)
        value[EDIT] = EDIT
    elif isinstance(value, list):
        for part in list(value):
            scribble(part)
        value.append(EDIT)
    elif isinstance(value, tuple):
        for part in value:
            scribble(part)


def edit_table(table):
    """Edit every mutable field of every row of a table, as a turn that writes into its table would."""
    for row in table.tools.values():
        for f in fields(row):
            scribble(getattr(row, f.name))


def nested(schema):
    """Whether a schema holds a mutable part below its top level, which a copy of the top level alone would share."""
    return any(isinstance(part, (dict, list)) for part in schema.values())


def kept(declaration):
    """What a join must leave as it is: the rows and the listed rows of the declaration, as deep copies."""
    return copy.deepcopy(declaration.rows), copy.deepcopy(declaration.listed_rows)


@pytest.mark.parametrize("join", JOINS)
@pytest.mark.parametrize("name", FIXTURES)
def test_an_edit_of_a_joined_table_reaches_neither_the_listing_nor_the_rows_of_the_declaration(name, join):
    declaration, listing = fixtures.declarations()[name]
    listing_before, rows_before = copy.deepcopy(listing), kept(declaration)
    table = getattr(declaration, join)(listing)
    assert table.tools and any(nested(row.schema) for row in table.tools.values())  # the edit reaches nested parts of a schema
    edit_table(table)
    assert listing == listing_before
    assert kept(declaration) == rows_before
    second = getattr(declaration, join)(listing)
    assert all(EDIT not in row.schema for row in second.tools.values())  # a later join of the same listing is clean


def test_the_carried_rows_of_a_binding_are_copies_in_the_table():
    """A tool that the binding carries keeps the description and the schema that the binding states in the table, as copies."""
    declaration, listing = fixtures.declarations()["aob"]
    table = declaration.table(listing)
    carried = [name for name in declaration.binding.carried if name in table.tools]
    assert carried
    for name in carried:
        row, stated = table.tools[name], declaration.rows[name]
        assert (row.description, row.schema) == (stated.description, stated.schema)
        assert row is not stated and row.schema is not stated.schema


def test_the_check_of_the_joins_sees_an_edit_that_reaches_what_a_table_shares():
    """The control of the check above: a table that holds the carried rows of the declaration as they are and rows with the
    schemas of the listing as they are, as a join without copies hands out, fails both comparisons of the check once it is edited."""
    declaration, listing = fixtures.declarations()["aob"]
    listing_before, rows_before = copy.deepcopy(listing), kept(declaration)
    shared = {name: declaration.rows[name] for name in declaration.binding.carried}
    shared.update({f"{server}.{tools[0].name}": ToolRow(name=tools[0].name, server=server, role="observe", schema=tools[0].inputSchema)
                   for server, tools in listing.items()})
    edit_table(Table(declaration, shared))
    assert listing != listing_before
    assert kept(declaration) != rows_before


def test_the_role_of_a_server_overrides_the_role_of_a_row_in_the_listed_table_alone():
    declaration, listing = fixtures.declarations()["rig"]
    server, role = fixtures.RIG_SERVER, "knowledge"
    overridden = replace(declaration, server_roles={server: role})
    listed, table = overridden.listed(listing), overridden.table(listing)
    shown = [name for name, row in declaration.rows.items()
             if row.server == server and row.role != role and name in listed.tools and name in table.tools]
    assert shown
    assert all(listed.tools[name].role == role for name in shown)
    assert all(table.tools[name].role == declaration.rows[name].role for name in shown)
    assert {name: row.role for name, row in overridden.rows.items()} == {name: row.role for name, row in declaration.rows.items()}
    # control: without a role of the server, the listed table gives each of these tools the role of its row, not the role above
    plain = declaration.listed(listing)
    assert all(plain.tools[name].role == declaration.rows[name].role != role for name in shown)
    # the table row of a tool that the binding carries is the row that the binding states: on the AssetOpsBench rows
    # get_failure_modes holds no each, since the server takes one component per call
    carrying, carrying_listing = fixtures.declarations()["aob"]
    carried = carrying.table(carrying_listing).tools
    assert "get_failure_modes" in carried and carried["get_failure_modes"].each is None
    # control: the table of the rig, whose row of that tool is the engine's, gives it the each of that row
    assert declaration.table(listing).tools["get_failure_modes"].each == "component"


# the three rows that do not fit, each planted into one tool of a copy of the contract file, with the words of its refusal
BAD_ROWS = [
    ("get_fix_history", {"bogus": 1}, "get_fix_history states bogus, which is neither a key of a tool entry nor a row key"),
    ("get_fix_history", {"role": "reader"}, "get_fix_history states the role 'reader'"),
    ("finish", {"write": "verdict"}, "finish states the write class 'verdict'"),
]


@pytest.fixture
def planted_contract(tmp_path, monkeypatch):
    """A writer of copies of the contract file of the rig that the load reads in place of the file, the cache of the load cleared
    before and after, so the rest of the session reads the file itself."""
    def write(change=None):
        data = json.loads(tool_contract.CONTRACT_PATH.read_text(encoding="utf-8"))
        if change is not None:
            data["tools"][change[0]].update(change[1])
        path = tmp_path / f"tool_contract_{len(list(tmp_path.iterdir()))}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setattr(tool_contract, "CONTRACT_PATH", path)
        tool_contract._file_contract.cache_clear()

    tool_contract._file_contract.cache_clear()
    yield write
    tool_contract._file_contract.cache_clear()


@pytest.mark.parametrize("tool, change, words", BAD_ROWS, ids=[next(iter(change)) for _t, change, _w in BAD_ROWS])
def test_a_contract_file_with_a_row_that_does_not_fit_is_refused_by_name_when_it_is_loaded(planted_contract, tool, change, words):
    planted_contract()  # control: the file as it stands loads
    assert tool in tool_contract.load_contract()["tools"]
    planted_contract((tool, change))
    with pytest.raises(ValueError, match=re.escape(words)):
        tool_contract.load_contract()
