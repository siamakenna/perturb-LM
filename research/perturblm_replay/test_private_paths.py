"""Exercise the boundary between the local operator and replay tools."""

import os

import pytest
from perturb_lm.engineering.replay_paths import private_path


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "private work"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("PERTURBLM_PRIVATE_ROOT", str(root))
    return root


def test_permitted_names_and_missing_leaf(workspace):
    folder = workspace / "run.ABC123" / "language"
    assert private_path(str(folder)) == folder
    assert not folder.exists()


@pytest.mark.parametrize("tail", ["..", "../outside", ".hidden", "a/../b", "a/.", "a//b", "b/"])
def test_traversal_and_ambiguous_names(workspace, tail):
    with pytest.raises(ValueError):
        private_path(str(workspace) + "/" + tail)


def test_prefix_sibling_and_root_refused(workspace):
    for bad in [str(workspace), "relative", str(workspace) + "-other/child"]:
        with pytest.raises(ValueError):
            private_path(bad)


def test_linked_or_dangling_ancestor(workspace):
    for name, target in [("alias", workspace.parent), ("broken", workspace / "missing")]:
        (workspace / name).symlink_to(target, target_is_directory=True)
        with pytest.raises(ValueError):
            private_path(str(workspace / name / "output"))


def test_owner_only_root_required(workspace, monkeypatch):
    workspace.chmod(0o755)
    with pytest.raises(ValueError):
        private_path(str(workspace / "output"))
    workspace.chmod(0o700)
    monkeypatch.setattr(os, "getuid", lambda: workspace.stat().st_uid + 1)
    with pytest.raises(ValueError):
        private_path(str(workspace / "output"))
