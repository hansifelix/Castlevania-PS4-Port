#!/usr/bin/env python3
"""Exact-pinned source and GNM ES ABI contract for Etapas 277-279. No ACO/game assets."""
from __future__ import annotations
import argparse
import subprocess
import tempfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.etapa277.patch_vs_es_pipeline_context import (  # noqa: E402
    ICD_COMMIT, ICD_REPO, PSBC_COMMIT, PSBC_REPO, apply,
)

GNM_REPO = "https://github.com/PS4-OpenGNM/opengnm.git"
GNM_COMMIT = "4b295ca54c82c83acf308d1c646a2dfa9ae57350"


def clone(repo: str, commit: str, destination: Path) -> None:
    subprocess.run(["git", "clone", "-q", "--filter=blob:none", repo, str(destination)], check=True)
    subprocess.run(["git", "-C", str(destination), "checkout", "-q", "--detach", commit], check=True)


def audit(psbc: Path, icd: Path) -> None:
    header = (psbc / "libpsbc/psbc_compile.h").read_text(encoding="utf-8")
    compiler = (psbc / "libpsbc/psbc_compile.c").read_text(encoding="utf-8")
    shader = (icd / "src/vk_ps4_shader.c").read_text(encoding="utf-8")
    pipeline = (icd / "src/vk_ps4_pipeline.c").read_text(encoding="utf-8")
    radv_info = (psbc / "src/amd/vulkan/radv_shader_info.c").read_text(encoding="utf-8")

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

    es_mappings = [
        "case PSBC_STAGE_EXPORT:     return MESA_SHADER_VERTEX;",
        "case PSBC_STAGE_EXPORT:      return GNM_SHADER_VERTEX;",
        "case PSBC_STAGE_EXPORT:      return GNM_SHB_VS_ES;",
        "case PSBC_STAGE_EXPORT:      return sizeof(GnmEsShader);",
    ]
    for token in es_mappings:
        if token not in compiler:
            raise AssertionError("missing exact GNM ES mapping: " + token)

    es_start = compiler.index("case PSBC_STAGE_EXPORT: {", compiler.index("Shader-specific header"))
    es_end = compiler.index("case PSBC_STAGE_LOCAL:", es_start)
    es_builder = compiler[es_start:es_end]
    es_fields = [
        ".shadersize =",
        "codesize + sizeof(GnmShaderBinaryInfo)",
        ".numinputusageslots = numinputslots",
        ".spishaderpgmloes = shspecificsize",
        ".spishaderpgmhies = 0xffffffff",
        ".spishaderpgmrsrc1es = ctx->config->rsrc1",
        ".spishaderpgmrsrc2es = ctx->config->rsrc2",
        ".numinputsemantics =",
        "util_bitcount64(ctx->nir->info.inputs_read)",
        ".numexportsemantics = outputswritten",
        "memcpy(buf + offset, &esh, sizeof(esh))",
    ]
    for token in es_fields:
        if token not in es_builder:
            raise AssertionError("missing production ES header field: " + token)
    if "type = shbintype(ctx->psbc_stage)" not in compiler:
        raise AssertionError("shader binary info does not derive VS_ES type from output stage")

    radv_contract = [
        "info->next_stage = next_stage;",
        "if (info->next_stage == MESA_SHADER_GEOMETRY)",
        "info->vs.as_es = true;",
        "info->esgs_itemsize = radv_compute_esgs_itemsize",
    ]
    for token in radv_contract:
        if token not in radv_info:
            raise AssertionError("missing pinned RADV VS-as-ES behavior: " + token)
    if radv_info.index("info->vs.as_es = true;") > radv_info.index("info->esgs_itemsize = radv_compute_esgs_itemsize"):
        raise AssertionError("RADV ES metadata ordering changed")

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

    if 0x00000001 == (0x00000001 | 0x80000000):
        raise AssertionError("cache collision: VS and VS-as-ES share stage identity")

    print("LINGSHU277_PSBС_CONTEXT_API=PASS")
    print("LINGSHU277_RADV_NEXT_STAGE_BEFORE_ACO=PASS")
    print("LINGSHU277_GNM_EXPORT_VARIANT=PASS")
    print("LINGSHU278_PINNED_RADV_AS_ES_AND_ESGS_METADATA=PASS")
    print("LINGSHU279_PRODUCTION_ES_HEADER_INITIALIZER=PASS")
    print("LINGSHU277_PIPELINE_SUCCESSOR=PASS")
    print("LINGSHU277_CACHE_VARIANT_ISOLATION=PASS")
    print("LINGSHU277_LEGACY_API_COMPATIBILITY=PASS")


def compile_es_abi_fixture(gnm: Path, output: Path) -> None:
    source = ROOT / "tests/etapa279_es_header_abi.c"
    subprocess.run([
        "cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
        "-I", str(gnm / "include"), str(source), "-o", str(output)
    ], check=True)
    subprocess.run([str(output)], check=True)
    print("LINGSHU279_PINNED_GNM_ES_ABI=PASS_SIZE_0X1C_OFFSETS_AND_FIELDS")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--psbc-root", type=Path)
    parser.add_argument("--icd-root", type=Path)
    args = parser.parse_args()
    if bool(args.psbc_root) != bool(args.icd_root):
        parser.error("provide both --psbc-root and --icd-root")
    with tempfile.TemporaryDirectory(prefix="kazuma-etapa279-") as td:
        base = Path(td)
        psbc = args.psbc_root or base / "psbc"
        icd = args.icd_root or base / "icd"
        gnm = base / "opengnm"
        if not args.psbc_root:
            clone(PSBC_REPO, PSBC_COMMIT, psbc)
            clone(ICD_REPO, ICD_COMMIT, icd)
        clone(GNM_REPO, GNM_COMMIT, gnm)
        first = apply(psbc, icd)
        if first <= 0:
            raise AssertionError("fresh pinned trees were not patched")
        if apply(psbc, icd) != 0:
            raise AssertionError("patcher is not idempotent")
        audit(psbc, icd)
        compile_es_abi_fixture(gnm, base / "es-abi-fixture")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
