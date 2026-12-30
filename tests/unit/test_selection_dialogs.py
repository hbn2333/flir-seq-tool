from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest


@pytest.mark.parametrize("value, expected", [
    ("", None), ("sample", Path("sample.seq")),
    ("sample.seq", Path("sample.seq")), ("sample.SEQ", Path("sample.SEQ")),
])
def test_normalize_seq_path(value, expected):
    from flir_seq_tool.selection_dialogs import normalize_seq_path
    assert normalize_seq_path(value) == expected


@pytest.mark.parametrize("value", ["a.csv", "a.", "a ", "CON.seq"])
def test_normalize_seq_path_rejects_invalid_names(value):
    from flir_seq_tool.selection_dialogs import normalize_seq_path
    with pytest.raises(ValueError):
        normalize_seq_path(value)


def test_choose_seq_export(fake_tk, tmp_path):
    from flir_seq_tool.selection_dialogs import SelectionDialogs
    roots, calls, behavior, _, _ = fake_tk
    behavior.value = str(tmp_path / "chosen.SEQ")
    assert SelectionDialogs().choose_seq_export(tmp_path, "suggested.seq") == Path(behavior.value)
    assert calls[0]["initialfile"] == "suggested.seq"
    assert calls[0]["initialdir"] == str(tmp_path)
    assert calls[0]["confirmoverwrite"] is False
    assert roots[0].destroyed


def test_seq_dialog_cancel_failure_and_thread_guard(fake_tk, tmp_path):
    from flir_seq_tool.selection_dialogs import SelectionDialogs
    roots, calls, behavior, _, TclError = fake_tk
    dialogs = SelectionDialogs()
    target = tmp_path / "not-created"
    assert dialogs.choose_seq_export(target, "a.seq") is None
    behavior.error = TclError("unavailable")
    with pytest.raises(RuntimeError, match="unavailable"):
        dialogs.choose_seq_export(target, "a.seq")
    with ThreadPoolExecutor(max_workers=1) as executor:
        with pytest.raises(RuntimeError, match="main thread"):
            executor.submit(dialogs.choose_seq_export, target, "a.seq").result()
    assert len(calls) == 2
    assert all(root.destroyed for root in roots)
    assert not target.exists()


@pytest.mark.parametrize("text, expected", [
    ("", None), ("experiment", Path("experiment.selection.json")),
    ("experiment.selection.json", Path("experiment.selection.json")),
    ("EXPERIMENT.SELECTION.JSON", Path("EXPERIMENT.SELECTION.JSON")),
])
def test_normalize_selection_path(text, expected):
    from flir_seq_tool.selection_dialogs import normalize_selection_path

    assert normalize_selection_path(text) == expected


@pytest.mark.parametrize("text", ["experiment.seq", "experiment.json", "experiment."])
def test_reject_incorrect_suffix(text):
    from flir_seq_tool.selection_dialogs import normalize_selection_path

    with pytest.raises(ValueError):
        normalize_selection_path(text)


@pytest.fixture
def fake_tk(monkeypatch):
    calls = []
    roots = []
    behavior = SimpleNamespace(value="", error=None)

    class Root:
        def __init__(self):
            self.destroyed = False
            self.hidden = False
            roots.append(self)

        def withdraw(self):
            self.hidden = True

        def destroy(self):
            self.destroyed = True

    class TclError(Exception):
        pass

    def dialog(**kwargs):
        calls.append(kwargs)
        if behavior.error:
            raise behavior.error
        return behavior.value

    monkeypatch.setitem(sys.modules, "tkinter", SimpleNamespace(
        Misc=Root, Tk=Root, TclError=TclError,
        filedialog=SimpleNamespace(asksaveasfilename=dialog, askopenfilename=dialog),
        messagebox=SimpleNamespace(askyesno=dialog, askyesnocancel=dialog, showinfo=dialog),
    ))
    return roots, calls, behavior, Root, TclError


@pytest.mark.parametrize("operation", ["save", "load", "confirm", "details"])
def test_dialog_parent_lifecycle_and_options(fake_tk, tmp_path, operation):
    from flir_seq_tool.selection_dialogs import SelectionDialogs

    roots, calls, behavior, Root, _ = fake_tk
    behavior.value = str(tmp_path / "chosen.selection.json")
    dialogs = SelectionDialogs()
    if operation == "save":
        assert dialogs.choose_save(tmp_path, "suggested.selection.json") == Path(behavior.value)
        assert calls[0]["confirmoverwrite"] is False
        assert calls[0]["initialfile"] == "suggested.selection.json"
        assert calls[0]["initialdir"] == str(tmp_path)
    elif operation == "load":
        assert dialogs.choose_load(tmp_path) == Path(behavior.value)
    elif operation == "confirm":
        behavior.value = False
        assert dialogs.confirm("Discard changes?") is False
    else:
        dialogs.show_details("full path")
        assert calls[0]["message"] == "full path"
    assert len(roots) == 1
    assert roots[0].hidden and roots[0].destroyed
    assert calls[0]["parent"] is roots[0]


def test_existing_tk_parent_is_not_destroyed(fake_tk, tmp_path):
    from flir_seq_tool.selection_dialogs import SelectionDialogs

    roots, calls, _, Root, _ = fake_tk
    parent = Root()
    assert SelectionDialogs(parent).choose_load(tmp_path) is None
    assert len(roots) == 1
    assert not parent.destroyed and not parent.hidden
    assert calls[0]["parent"] is parent


def test_cancel_and_backend_failure_create_no_files(fake_tk, tmp_path):
    from flir_seq_tool.selection_dialogs import SelectionDialogs

    roots, _, behavior, _, TclError = fake_tk
    initial = tmp_path / "not-created"
    dialogs = SelectionDialogs(parent=object())
    assert dialogs.choose_save(initial, "a.selection.json") is None
    behavior.error = TclError("backend unavailable")
    with pytest.raises(RuntimeError, match="backend unavailable"):
        dialogs.choose_load(initial)
    assert all(root.destroyed for root in roots)
    assert not initial.exists()


def test_worker_thread_cannot_open_dialog(fake_tk, tmp_path):
    from flir_seq_tool.selection_dialogs import SelectionDialogs

    roots, calls, _, _, _ = fake_tk
    with ThreadPoolExecutor(max_workers=1) as executor:
        job = executor.submit(SelectionDialogs().choose_load, tmp_path)
        with pytest.raises(RuntimeError, match="main thread"):
            job.result()
    assert not roots and not calls


@pytest.mark.parametrize("kind", ["csv", "png"])
def test_analysis_export_dialog_normalizes_suffix_and_preserves_parent_lifecycle(fake_tk, tmp_path, kind):
    from flir_seq_tool.selection_dialogs import SelectionDialogs
    roots, calls, behavior, _, _ = fake_tk
    behavior.value = str(tmp_path / "result")
    chosen = SelectionDialogs().choose_analysis_export(kind, tmp_path, f"suggested.{kind}")
    assert chosen == tmp_path / f"result.{kind}"
    assert calls[0]["confirmoverwrite"] is False
    assert calls[0]["initialfile"] == f"suggested.{kind}"
    assert roots[0].destroyed
    behavior.value = str(tmp_path / "bad.seq")
    with pytest.raises(ValueError, match="filename"):
        SelectionDialogs().choose_analysis_export(kind, tmp_path, "result")
    behavior.value = ""
    assert SelectionDialogs().choose_analysis_export(kind, tmp_path, "result") is None


@pytest.mark.parametrize('value, expected', [('', None), ('demo', Path('demo.mp4')),
    ('demo.MP4', Path('demo.MP4'))])
def test_normalize_video_path(value, expected):
    from flir_seq_tool.selection_dialogs import normalize_video_path
    assert normalize_video_path(value) == expected


@pytest.mark.parametrize('value', ['demo.seq', 'demo.', 'demo ', 'CON.mp4'])
def test_invalid_video_path(value):
    from flir_seq_tool.selection_dialogs import normalize_video_path
    with pytest.raises(ValueError):
        normalize_video_path(value)


def test_video_save_as(fake_tk, tmp_path):
    from flir_seq_tool.selection_dialogs import SelectionDialogs
    roots, calls, behavior, _, _ = fake_tk
    behavior.value = str(tmp_path / 'movie')
    assert SelectionDialogs().choose_video_export(tmp_path, 'suggested.mp4') == tmp_path / 'movie.mp4'
    assert calls[0]['confirmoverwrite'] is False
    assert calls[0]['initialfile'] == 'suggested.mp4'
    assert roots[0].destroyed


def test_video_speed_parent_and_cancel(fake_tk, monkeypatch):
    import flir_seq_tool.selection_dialogs as module
    roots, _, _, _, _ = fake_tk
    monkeypatch.setattr(module, '_speed_dialog', lambda tk, parent: 5)
    assert module.SelectionDialogs().choose_video_speed() == 5
    assert roots[0].destroyed
    monkeypatch.setattr(module, '_speed_dialog', lambda tk, parent: None)
    assert module.SelectionDialogs().choose_video_speed() is None
    with ThreadPoolExecutor(max_workers=1) as executor:
        with pytest.raises(RuntimeError, match='main thread'):
            executor.submit(module.SelectionDialogs().choose_video_speed).result()


@pytest.mark.parametrize("answer,expected", [(True, "save"), (False, "discard"), (None, "cancel")])
def test_unsaved_open_three_choices(fake_tk, answer, expected):
    from flir_seq_tool.selection_dialogs import SelectionDialogs
    roots, calls, behavior, _, _ = fake_tk
    behavior.value = answer
    assert SelectionDialogs().choose_unsaved_action("Candidate range; no results") == expected
    assert calls[0]["message"] == "Candidate range; no results"
    assert "Save and open" in calls[0]["detail"]
    assert roots[0].destroyed


@pytest.mark.parametrize('answer,expected', [(True, 'apply'), (False, 'discard'), (None, 'cancel')])
def test_unapplied_temperature_limits_choices(fake_tk, answer, expected):
    from flir_seq_tool.selection_dialogs import SelectionDialogs
    roots, calls, behavior, _, _ = fake_tk
    behavior.value = answer
    assert SelectionDialogs().choose_color_draft_action('Unapplied Min/Max') == expected
    assert 'Unapplied temperature limits' in calls[0]['title']
    assert 'Apply' in calls[0]['detail']
    assert roots[0].destroyed
    with ThreadPoolExecutor(max_workers=1) as executor:
        with pytest.raises(RuntimeError, match='main thread'):
            executor.submit(SelectionDialogs().choose_color_draft_action, 'limits').result()


def test_open_sequence_uses_native_source_dialog_and_rejects_other_extensions(fake_tk, tmp_path):
    from flir_seq_tool.selection_dialogs import SelectionDialogs
    roots, calls, behavior, _, _ = fake_tk
    dialogs = SelectionDialogs()
    behavior.value = str(tmp_path / "source.SEQ")
    assert dialogs.choose_seq_open(tmp_path) == Path(behavior.value)
    assert calls[0]["title"] == "Open sequence"
    assert ("FLIR SEQ", "*.seq") in calls[0]["filetypes"]
    assert ("Cropped temperature sequence", "*.tseq") in calls[0]["filetypes"]
    behavior.value = str(tmp_path / "cropped.TSEQ")
    assert dialogs.choose_seq_open(tmp_path) == Path(behavior.value)
    behavior.value = ""
    assert dialogs.choose_seq_open(tmp_path) is None
    behavior.value = str(tmp_path / "setup.selection.json")
    with pytest.raises(ValueError, match="seq"):
        dialogs.choose_seq_open(tmp_path)
    assert all(root.destroyed for root in roots)


def test_temperature_sequence_save_as(fake_tk, tmp_path):
    from flir_seq_tool.selection_dialogs import SelectionDialogs

    roots, calls, behavior, _, _ = fake_tk
    dialogs = SelectionDialogs()
    behavior.value = str(tmp_path / "crop")
    assert dialogs.choose_temperature_sequence_export(tmp_path, "suggested.tseq") == tmp_path / "crop.tseq"
    assert calls[0]["filetypes"] == [("Cropped temperature sequence", "*.tseq")]
    assert calls[0]["initialfile"] == "suggested.tseq"
    assert calls[0]["confirmoverwrite"] is False
    behavior.value = str(tmp_path / "CON.tseq")
    with pytest.raises(ValueError, match="reserved"):
        dialogs.choose_temperature_sequence_export(tmp_path, "suggested.tseq")
    assert all(root.destroyed for root in roots)
