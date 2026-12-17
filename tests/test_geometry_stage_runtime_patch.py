#!/usr/bin/env python3
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.etapa274.patch_geometry_stage_runtime import PATCHES, PatchError, apply_patch


class GeometryStagePatchTests(unittest.TestCase):
    def make_tree(self, root: Path) -> None:
        for relative, replacements in PATCHES.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n\n".join(before for before, _ in replacements) + "\n", encoding="utf-8")

    def test_all_exact_pinned_anchors_are_patched(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.make_tree(root)
            expected = sum(len(v) for v in PATCHES.values())
            self.assertEqual(apply_patch(root), expected)
            for relative, replacements in PATCHES.items():
                content = (root / relative).read_text(encoding="utf-8")
                for _, after in replacements:
                    self.assertIn(after, content)

    def test_patch_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.make_tree(root)
            self.assertEqual(apply_patch(root), sum(len(v) for v in PATCHES.values()))
            self.assertEqual(apply_patch(root), 0)

    def test_source_drift_fails_before_any_write(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.make_tree(root)
            first = root / next(iter(PATCHES))
            original = first.read_text(encoding="utf-8")
            last_relative = list(PATCHES)[-1]
            (root / last_relative).write_text("upstream drift", encoding="utf-8")
            with self.assertRaises(PatchError):
                apply_patch(root)
            self.assertEqual(first.read_text(encoding="utf-8"), original)

    def test_symlinked_source_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.make_tree(root)
            relative = next(iter(PATCHES))
            path = root / relative
            target = root / "outside.cpp"
            target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            path.unlink()
            path.symlink_to(target)
            with self.assertRaises(PatchError):
                apply_patch(root)

    def test_symlinked_root_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            actual = base / "actual"
            actual.mkdir()
            alias = base / "alias"
            alias.symlink_to(actual, target_is_directory=True)
            with self.assertRaises(PatchError):
                apply_patch(alias)


if __name__ == "__main__":
    unittest.main()
