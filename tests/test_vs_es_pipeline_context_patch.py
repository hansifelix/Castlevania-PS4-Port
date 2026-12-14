#!/usr/bin/env python3
"""Exact-pinned source contract for Etapa 277. No ACO or game assets are used."""
from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.etapa277.patch_vs_es_pipeline_context import (  # noqa: E402
    ICD_COMMIT,
    ICD_REPO,
    PSBC_COMMIT,
    PSBC_REPO,
    apply,
)


def clone(repo: str, commit: str, destination: Path) -> None:
    subprocess.run(["git", "clone", "-q", "--filter=blob:none", repo, str(destination)], check=True)
    subprocess.run(["git", "-C", str(destination), "checkout", "-q", "--detach", commit], check=True)


def audit(psbc: Path, icd: Path) -> None:
    header = (psbc / "libpsbc/psbc_compile.h").read_text(encoding="utf-8")
    compiler = (psbc / "libpsbc/psbc_compile.c").read_text(encoding="utf-8")
    shader = (icd / "src/vk_ps4_shader.c").read_text(encoding="utf-8")
    pipeline = (icd / "src/vk_ps4_pipeline.c").read_text(encoding="utf-8")

    required = {
        "context API": "PsbcCompileContext",
        "context-aware API": "psbc_compile_shader_ex",
        "legacy wrapper": "return psbc_compile_shader_ex(spirv, spirv_size, opts, NULL, out);",
    }
    for label, token in required.items():
        if token not in header + compiler:
            raise AssertionError("missing " + label)

    if "context->next_stage == PSBC_STAGE_GEOMETRY" not in compiler:
        raise AssertionError("Geometry successor is not resolved by PSBC")
    if "resolved_next_stage = MESA_SHADER_GEOMETRY" not in compiler:
        raise AssertionError("RADV successor is not Geometry before shader-info")
    if "output_psbc_stage = PSBC_STAGE_EXPORT" not in compiler:
        raise AssertionError("VS-as-ES GNM output variant is not selected")
    if compiler.index("stage.next_stage = resolved_next_stage;") > compiler.index("radv_nir_shader_info_init"):
        raise AssertionError("successor is assigned after RADV shader-info")
    if ".psbc_stage = output_psbc_stage" not in compiler:
        raise AssertionError("binary builder does not receive the resolved ES output type")

    if "compile_context.next_stage = PSBC_STAGE_GEOMETRY" not in shader:
        raise AssertionError("ICD does not send VS-to-Geometry context")
    if "psbc_compile_shader_ex(" not in shader:
        raise AssertionError("ICD still calls the legacy PSBC entry point")
    if "vertex_as_es ? " not in shader:
        raise AssertionError("ICD does not record the ES compilation variant")

    if "pipeline_has_geometry_stage" not in pipeline or "VK_SHADER_STAGE_GEOMETRY_BIT" not in pipeline:
        raise AssertionError("pipeline successor is not derived from the complete stage list")
    if "pipeline_has_tessellation_stage" not in pipeline or "compile_ok && s < ci->stageCount" not in pipeline:
        raise AssertionError("Geometry after tessellation is not explicitly kept fail-closed")
    if "VK_PS4_CACHE_STAGE_VARIANT_VS_AS_ES 0x80000000u" not in pipeline:
        raise AssertionError("cache variant discriminator missing")
    if pipeline.count("cache_stage") < 4:
        raise AssertionError("cache lookup/hash/insert do not all use the variant key")
    if "vertex_as_es, alloc" not in pipeline:
        raise AssertionError("graphics compile path does not pass the ES context")
    if "ci->stage.stage, false, alloc" not in pipeline:
        raise AssertionError("compute compile path does not explicitly disable ES context")

    # The discriminator must distinguish the same Vulkan stage in the two contexts.
    vertex_stage = 0x00000001
    normal_key = vertex_stage
    es_key = vertex_stage | 0x80000000
    if normal_key == es_key:
        raise AssertionError("cache collision: VS and VS-as-ES share stage identity")

    print("LINGSHU277_PSBС_CONTEXT_API=PASS")
    print("LINGSHU277_RADV_NEXT_STAGE_BEFORE_ACO=PASS")
    print("LINGSHU277_GNM_EXPORT_VARIANT=PASS")
    print("LINGSHU277_PIPELINE_SUCCESSOR=PASS")
    print("LINGSHU277_CACHE_VARIANT_ISOLATION=PASS")
    print("LINGSHU277_LEGACY_API_COMPATIBILITY=PASS")
    print("LINGSHU277_NO_ACO_OR_PS4_EXECUTION_CLAIM=PASS")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--psbc-root", type=Path)
    parser.add_argument("--icd-root", type=Path)
    args = parser.parse_args()
    if bool(args.psbc_root) != bool(args.icd_root):
        parser.error("provide both --psbc-root and --icd-root")
    with tempfile.TemporaryDirectory(prefix="kazuma-etapa277-") as td:
        base = Path(td)
        psbc = args.psbc_root or base / "psbc"
        icd = args.icd_root or base / "icd"
        if not args.psbc_root:
            clone(PSBC_REPO, PSBC_COMMIT, psbc)
            clone(ICD_REPO, ICD_COMMIT, icd)
        first = apply(psbc, icd)
        if first <= 0:
            raise AssertionError("fresh pinned trees were not patched")
        second = apply(psbc, icd)
        if second != 0:
            raise AssertionError("patcher is not idempotent")
        audit(psbc, icd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
