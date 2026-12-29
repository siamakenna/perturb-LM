"""Offline tests for the staging boundary."""

import hashlib

import inputs
import pytest


def item(data=b"synthetic"):
    return inputs.Asset(
        "dir/file", "https://example.invalid/test", len(data), hashlib.sha256(data).hexdigest()
    )


def test_pinned_inventory():
    files = list(inputs.assets({"cp", "rx", "uniprot", "hgnc"}))
    assert len({f.path for f in files}) == len(files) == 17
    assert all(f.url.startswith("https://") and len(f.sha) == 64 for f in files)
    assert sum(f.size for f in files if f.path.startswith(("cp/", "rx/"))) == 2030951590


def test_authorization_precedes_network(tmp_path, monkeypatch):
    monkeypatch.setattr(inputs, "download", lambda *_: pytest.fail("attempted network"))
    with pytest.raises(ValueError, match="rx-authorized"):
        inputs.stage(tmp_path, {"rx", "cp"}, fetch=True)
    with pytest.raises(ValueError, match="absent"):
        inputs.stage(tmp_path, {"rx"})


def test_refuse_checkout():
    with pytest.raises(ValueError, match="outside"):
        inputs.stage(inputs.HERE, {"cp"})


def test_existing_bytes_and_drift(tmp_path, monkeypatch):
    a = item()
    monkeypatch.setattr(inputs, "assets", lambda _: [a])
    monkeypatch.setattr(inputs, "download", lambda *_: pytest.fail("attempted replacement"))
    file = tmp_path / a.path
    file.parent.mkdir()
    file.write_bytes(b"synthetic")
    assert inputs.stage(tmp_path, {"cp"}, fetch=True) == [a]
    for bad in (b"synthetiC", b"short"):
        file.write_bytes(bad)
        with pytest.raises(ValueError, match="differs"):
            inputs.stage(tmp_path, {"cp"}, fetch=True)
        assert file.read_bytes() == bad


def test_reject_symlink(tmp_path, monkeypatch):
    monkeypatch.setattr(inputs, "assets", lambda _: [item()])
    (tmp_path / "dir").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="link"):
        inputs.stage(tmp_path, {"cp"}, fetch=True)


def test_detect_manifest_edits(tmp_path, monkeypatch):
    (tmp_path / "cp.json").write_text("{}")
    monkeypatch.setattr(inputs, "MANIFESTS", tmp_path)
    with pytest.raises(ValueError, match="Unexpected manifest"):
        list(inputs.assets({"cp"}))


def test_rx_transport_enforces_https_and_integrity(tmp_path, monkeypatch):
    from types import SimpleNamespace

    record = item()
    a = inputs.Asset("rx/test", record.url, record.size, record.sha)
    dest = tmp_path / a.path
    payload = b"synthetiC"

    def fake(cmd, **kwargs):
        assert cmd[:2] == ["curl", "-q"]
        for key in ("--proto", "--proto-redir"):
            assert cmd[cmd.index(key) + 1] == "=https"
        assert "--insecure" not in cmd and "-k" not in cmd
        assert cmd[cmd.index("--max-filesize") + 1] == str(a.size)
        (dest.parent / cmd[cmd.index("--output") + 1]).write_bytes(payload)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(inputs.subprocess, "run", fake)
    with pytest.raises(ValueError, match="differs"):
        inputs.download(a, dest)
    assert not dest.exists()
    payload = b"synthetic"
    inputs.download(a, dest)
    assert dest.read_bytes() == payload
    with pytest.raises(FileExistsError):
        inputs.download(a, dest)


def test_curl_for_public_snapshots(tmp_path, monkeypatch):
    a = item()
    monkeypatch.setattr(inputs, "assets", lambda parts: [a])
    monkeypatch.setattr(inputs, "download", lambda *_: pytest.fail("wrong transport"))

    def fetch(record, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"synthetic")

    monkeypatch.setattr(inputs, "download_rx", fetch)
    assert inputs.stage(tmp_path, {"cp"}, fetch=True, use_curl=True) == [a]
    with pytest.raises(ValueError, match="rx-authorized"):
        inputs.stage(tmp_path, {"rx"}, fetch=True, use_curl=True)
