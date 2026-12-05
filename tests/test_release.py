"""What a release tag must agree with before anything is published."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("release", ROOT / "tools" / "release.py")
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)

CHANGELOG = """# Changelog

## [Unreleased]

- Something not yet released.

## [0.2.0b1] - 2026-11-20

- The printer agent.
- The camera.

## [0.1.0] - 2026-11-10

- The core.
"""


def test_the_tag_must_name_the_package_version():
    release.check_tag("v0.2.0b1", "0.2.0b1")
    for tag in ("0.2.0b1", "v0.2.0", "v0.2.0b1-fix", "orca-plugin-0.2.0b1"):
        with pytest.raises(release.ReleaseError):
            release.check_tag(tag, "0.2.0b1")


@pytest.mark.parametrize(
    "version,pre", [("0.1.0", False), ("1.2.3", False), ("0.2.0b1", True), ("0.2.0rc2", True), ("0.2.0a1", True)]
)
def test_alpha_beta_and_rc_are_prereleases(version, pre):
    assert release.is_prerelease(version) is pre


def test_a_version_outside_the_scheme_is_refused():
    for version in ("0.2", "0.2.0-beta", "v0.2.0", "0.2.0.dev1"):
        with pytest.raises(release.ReleaseError):
            release.is_prerelease(version)


def test_the_title_follows_the_bamdude_naming():
    assert release.title("0.1.0") == "OrcaBamDude v0.1.0"
    assert release.title("0.2.0b1") == "OrcaBamDude v0.2.0b1 (pre-release)"


def test_the_notes_are_the_versions_changelog_section():
    assert release.notes(CHANGELOG, "0.2.0b1") == "- The printer agent.\n- The camera."
    assert release.notes(CHANGELOG, "0.1.0") == "- The core."


def test_a_version_without_its_changelog_section_is_refused():
    with pytest.raises(release.ReleaseError):
        release.notes(CHANGELOG, "0.3.0")
    with pytest.raises(release.ReleaseError):
        release.notes("# Changelog\n\n## [0.3.0] - 2026-12-01\n\n## [0.2.0]\n", "0.3.0")  # empty section


def test_the_package_version_is_read_from_the_source():
    from orca_bamdude import __version__

    assert release.package_version(ROOT) == __version__


# -- Orca Cloud (cloud.orcaslicer.com/wiki, "Publish from GitHub") ------------------------------------------------------

LINK = "https://github.com/kainpl/orca-bamdude/releases/tag/v1.0.0"
DESCRIPTION = "OrcaBamDude sends sliced plates from OrcaSlicer to a BamDude print farm. " * 3


def test_orca_cloud_metadata_carries_the_version_the_notes_and_the_description():
    meta = release.cloud_metadata("1.0.0", "- One.\n- Two.", DESCRIPTION, "docs/orca-cloud.md", LINK)
    assert meta == {
        "version": "1.0.0",
        "changelog": "- One.\n- Two.",
        "description": DESCRIPTION,
        "description_path": "docs/orca-cloud.md",
    }


def test_long_notes_are_cut_at_a_whole_entry_and_link_the_full_notes():
    notes = "\n".join(f"- Entry {n}: " + "ж" * 300 for n in range(40))
    text = release.cloud_changelog(notes, LINK)
    assert len(text.encode("utf-8")) <= release.CLOUD_CHANGELOG_BYTES
    assert text.endswith(LINK)
    kept = [line for line in text.splitlines() if line.startswith("- ")]
    assert kept and all(line in notes.splitlines() for line in kept)  # whole entries only


@pytest.mark.parametrize("version", ["1.0.0b1", "1.0.0rc2"])
def test_orca_cloud_takes_a_stable_version_only(version):
    with pytest.raises(release.ReleaseError):
        release.cloud_metadata(version, "- One.", DESCRIPTION, "docs/orca-cloud.md", LINK)


@pytest.mark.parametrize("description", ["Too short.", "x" * 10_001])
def test_a_listing_description_out_of_orca_clouds_bounds_is_refused(description):
    with pytest.raises(release.ReleaseError):
        release.cloud_metadata("1.0.0", "- One.", description, "docs/orca-cloud.md", LINK)


def test_the_repositorys_listing_description_fits_orca_cloud():
    text = (ROOT / "docs" / "orca-cloud.md").read_text(encoding="utf-8")
    assert release.CLOUD_DESCRIPTION_MIN <= len(text) <= release.CLOUD_DESCRIPTION_MAX
