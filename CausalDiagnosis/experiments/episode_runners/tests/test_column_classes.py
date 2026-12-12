"""The class of every column of scores.csv, declared once beside the writer (run_folder_layout.COLUMN_CLASSES), from which the
public side of the episode explorer and the table of the tracking export derive what they show and send: every column of the
writer has exactly one class and no class names a column that the writer lacks; the public side shows the bookkeeping less the
columns that it keeps on the hidden side, the cached prompt tokens and the saved steps among those it shows; the table of the
export holds the columns of the verifier that are no hidden fact less those that it leaves out, in the order of the writer, and
its means and totals hold no hidden fact; and every column that a reader leaves out by name is one that its class alone would
show or send, so that a column renamed at the writer leaves no exclusion behind. Each test has a control."""
from CausalDiagnosis.episode_viewer.explorer import data
from CausalDiagnosis.experiments.episode_runners import run_folder_layout as layout
from CausalDiagnosis.performance import tracking_export as export

LATER = "made_up_later_column"  # a made-up name of a column that a later writer adds
SENT = {layout.OUTCOME, layout.BOOKKEEPING}  # the classes whose columns the export may send


def class_problems(columns, classes):
    """The columns of the writer that no class or more than one class names, and the names of a class that the writer lacks."""
    named = [column for names in classes.values() for column in names]
    return [column for column in columns if named.count(column) != 1] + [column for column in named if column not in columns]


def derivation_problems(listed, columns, kept, left_out):
    """What breaks the derivation of a reader's list from the classes: a listed name that is not among the given columns of a class
    that the reader takes, a column of such a class that is neither listed nor left out, and a name left out that the classes
    alone would not list or that the list holds as well."""
    taken = [column for column in columns if layout.class_of(column) in kept]
    return ([name for name in listed if name not in taken] + [column for column in taken if column not in listed and column not in left_out]
            + [name for name in left_out if name not in taken or name in listed])


def explorer_problems(listed=data.PUBLIC_SCORE_COLUMNS, left_out=data.BOOKKEEPING_LEFT_OUT):
    """The breaks of the derivation of the public score columns of the explorer, over every column of the writer."""
    return derivation_problems(listed, layout.COLUMNS, {layout.BOOKKEEPING}, left_out)


def export_problems(table=export.TABLE_SCORES, means=export.MEAN_SCORES, totals=export.SCORE_TOTALS, left_out=export.TABLE_SCORES_LEFT_OUT):
    """The breaks of the derivation of the table of the export, a mean that is no column of the verifier that the export may send,
    and a total that is no column of the writer that the export may send."""
    return (derivation_problems(table, layout.SCORE_COLUMNS, SENT, left_out)
            + [name for name in means if name not in layout.SCORE_COLUMNS or layout.class_of(name) not in SENT]
            + [name for name in totals if layout.class_of(name) not in SENT])


def test_every_column_of_scores_csv_has_one_class():
    """A column that the writer adds without a class fails here, and so does a class that names a column twice or one that the
    writer lacks; every class is one of the three that the readers know."""
    assert class_problems(layout.COLUMNS, layout.COLUMN_CLASSES) == []
    assert set(layout.COLUMN_CLASSES) == {layout.HIDDEN_FACT, layout.OUTCOME, layout.BOOKKEEPING}
    # control: a column added to the writer without a class, a column of the bookkeeping named among the outcomes as well and a
    # name of a class that the writer lacks are each reported, and the column without a class has none
    bookkept = layout.COLUMN_CLASSES[layout.BOOKKEEPING][0]
    twice = {**layout.COLUMN_CLASSES, layout.OUTCOME: (*layout.COLUMN_CLASSES[layout.OUTCOME], bookkept)}
    lacked = {**layout.COLUMN_CLASSES, layout.BOOKKEEPING: (*layout.COLUMN_CLASSES[layout.BOOKKEEPING], LATER)}
    assert class_problems((*layout.COLUMNS, LATER), layout.COLUMN_CLASSES) == [LATER]
    assert class_problems(layout.COLUMNS, twice) == [bookkept]
    assert class_problems(layout.COLUMNS, lacked) == [LATER]
    assert layout.class_of(LATER) is None and layout.class_of(bookkept) == layout.BOOKKEEPING


def test_the_public_side_of_the_explorer_shows_the_bookkeeping_less_the_columns_that_it_keeps_on_the_hidden_side():
    """No outcome of the verifier and no hidden fact reaches the public side of the page, every column of the bookkeeping is shown
    or kept back by name, and the cached prompt tokens and the saved steps are shown."""
    assert explorer_problems() == []
    assert {"cached_tokens", "saved_steps"} <= data.PUBLIC_SCORE_COLUMNS
    # control: a hidden fact and an outcome on the public side, a column of the bookkeeping neither shown nor kept back, and a
    # column kept back under a name that the writer lacks or that the public side shows are each reported
    hidden, outcome = layout.COLUMN_CLASSES[layout.HIDDEN_FACT][0], layout.COLUMN_CLASSES[layout.OUTCOME][0]
    shown = min(data.PUBLIC_SCORE_COLUMNS)
    assert sorted(explorer_problems(listed=data.PUBLIC_SCORE_COLUMNS | {hidden, outcome})) == sorted([hidden, outcome])
    assert explorer_problems(listed=data.PUBLIC_SCORE_COLUMNS - {shown}) == [shown]
    assert explorer_problems(left_out=(*data.BOOKKEEPING_LEFT_OUT, LATER)) == [LATER]
    assert explorer_problems(left_out=(*data.BOOKKEEPING_LEFT_OUT, shown)) == [shown]


def test_the_table_of_the_export_holds_the_columns_of_the_verifier_that_are_no_hidden_fact_less_those_that_it_leaves_out():
    """The table holds every column of the verifier whose class is an outcome or bookkeeping, in the order of the writer, but the
    columns that the export leaves out by name, and neither its means nor its totals hold a hidden fact."""
    assert export_problems() == []
    assert list(export.TABLE_SCORES) == [column for column in layout.SCORE_COLUMNS if column in export.TABLE_SCORES]
    # control: a hidden fact in the table, in the means and in the totals, a column of the verifier neither sent nor left out, and
    # a column left out under a name that the writer lacks are each reported
    hidden = next(column for column in layout.SCORE_COLUMNS if layout.class_of(column) == layout.HIDDEN_FACT)
    sent = export.TABLE_SCORES[0]
    assert export_problems(table=(*export.TABLE_SCORES, hidden)) == [hidden]
    assert export_problems(means=(*export.MEAN_SCORES, hidden)) == [hidden]
    assert export_problems(totals=(*export.SCORE_TOTALS, hidden)) == [hidden]
    assert export_problems(table=export.TABLE_SCORES[1:]) == [sent]
    assert export_problems(left_out=(*export.TABLE_SCORES_LEFT_OUT, LATER)) == [LATER]
