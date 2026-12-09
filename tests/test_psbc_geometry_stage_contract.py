#!/usr/bin/env python3
"""Source-contract audit for the pinned PSBC Geometry and Export shader paths.

This intentionally does not claim ACO compilation or PS4 execution. It checks
that the exact pinned source keeps its stage/type/header mappings and exposes
the standalone next-stage limitation that prevents assuming a VS->ES path.
"""
from __future__ import annotations
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

COMMIT = "28697f007862427ebec54388ec972ce6e3545912"
REPO = "https://github.com/PS4-OpenGNM/opengnm-psbc.git"


def function_body(source: str, signature: str) -> str:
    start = source.find(signature)
    if start < 0:
        raise AssertionError("missing function: " + signature)
    brace = source.find("{", start)
    if brace < 0:
        raise AssertionError("missing function body: " + signature)
    depth = 0
    for i in range(brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:i]
    raise AssertionError("unterminated function: " + signature)


def case_value(body: str, case: str, expected: str) -> None:
    match = re.search(r"case\s+" + re.escape(case) + r"\s*:\s*return\s+([^;]+);", body)
    if not match or match.group(1).strip() != expected:
        raise AssertionError(f"{case} mapping mismatch; expected {expected}")


def audit(root: Path) -> None:
    source = (root / "libpsbc/psbc_compile.c").read_text(encoding="utf-8")
    header = (root / "libpsbc/psbc_compile.h").read_text(encoding="utf-8")

    mappings = {
        "psbc_to_mesa_stage": {
            "PSBC_STAGE_GEOMETRY": "MESA_SHADER_GEOMETRY",
            "PSBC_STAGE_EXPORT": "MESA_SHADER_VERTEX",
        },
        "gnmshtype": {
            "PSBC_STAGE_GEOMETRY": "GNM_SHADER_GEOMETRY",
            "PSBC_STAGE_EXPORT": "GNM_SHADER_VERTEX",
        },
        "shbintype": {
            "PSBC_STAGE_GEOMETRY": "GNM_SHB_GS",
            "PSBC_STAGE_EXPORT": "GNM_SHB_VS_ES",
        },
        "headershsize": {
            "PSBC_STAGE_GEOMETRY": "sizeof(GnmGsShader)",
            "PSBC_STAGE_EXPORT": "sizeof(GnmEsShader)",
        },
    }
    for name, cases in mappings.items():
        body = function_body(source, "static " + ("mesa_shader_stage " if name == "psbc_to_mesa_stage" else "GnmShaderType " if name == "gnmshtype" else "GnmShaderBinaryType " if name == "shbintype" else "uint32_t ") + name + "(")
        for case, expected in cases.items():
            case_value(body, case, expected)

    enum = re.search(r"typedef enum\s*\{(.*?)\}\s*PsbcStage;", header, re.S)
    if not enum:
        raise AssertionError("PsbcStage enum missing")
    for token in ("PSBC_STAGE_GEOMETRY", "PSBC_STAGE_EXPORT"):
        if token not in enum.group(1):
            raise AssertionError("stage enum missing " + token)

    if "case PSBC_STAGE_GEOMETRY: {" not in source or "const GnmGsShader gsh" not in source:
        raise AssertionError("Geometry-specific GNM header construction missing")
    if "case PSBC_STAGE_EXPORT: {" not in source or "const GnmEsShader esh" not in source:
        raise AssertionError("Export-shader GNM header construction missing")

    # PSBC_STAGE_EXPORT maps to MESA_SHADER_VERTEX, so the standalone
    # next_stage switch currently chooses FRAGMENT. In the pinned RADV
    # shader-info pass, VS is marked as_es only when next_stage is GEOMETRY.
    # This catches the dangerous case where an ES header wraps ordinary VS ISA.
    shader_info = (root / "src/amd/vulkan/radv_shader_info.c").read_text(encoding="utf-8")
    if not re.search(
        r"if\\s*\\(info->next_stage == MESA_SHADER_GEOMETRY\\)\\s*"
        r"\\{\\s*info->vs.as_es = true;",
        shader_info,
    ):
        raise AssertionError("pinned RADV VS-as-ES condition changed; review pipeline context")
    
    stage = function_body(source, "PsbcResult psbc_compile_shader(")
    if "case MESA_SHADER_VERTEX:    stage.next_stage = MESA_SHADER_FRAGMENT;" not in stage:
        raise AssertionError("standalone Vertex next_stage changed; review ES assumptions")
    if "case MESA_SHADER_GEOMETRY:  stage.next_stage = MESA_SHADER_FRAGMENT;" not in stage:
        raise AssertionError("standalone Geometry next_stage changed; review GS assumptions")
    if "MESA_SHADER_GEOMETRY" not in stage or "previous_stage = MESA_SHADER_VERTEX" not in stage:
        raise AssertionError("standalone Geometry compiler context changed; review ABI")
    if "PSBC_STAGE_EXPORT" not in header or "PSBC_STAGE_EXPORT" not in source:
        raise AssertionError("Export stage API path missing")

    print("LINGSHU275_PSBC_GEOMETRY_HEADER=CONFIRMED_SOURCE_MAPPING_ONLY")
    print("LINGSHU275_PSBC_EXPORT_HEADER=CONFIRMED_SOURCE_MAPPING_ONLY")
    print("LINGSHU275_STANDALONE_VERTEX_NEXT_STAGE=FRAGMENT_REQUIRES_CONTEXT_REVIEW_FOR_ES")
    print("LINGSHU276_EXPORT_VARIANT_AS_ES=NOT_SELECTED_WITH_STANDALONE_FRAGMENT_NEXT_STAGE")
    print("LINGSHU275_NO_ACO_OR_PS4_EXECUTION_CLAIM=PASS")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    if args.source:
        audit(args.source)
    else:
        with tempfile.TemporaryDirectory(prefix="kazuma-etapa275-") as td:
            root = Path(td) / "psbc"
            subprocess.run(["git", "clone", "-q", "--filter=blob:none", REPO, str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "checkout", "-q", "--detach", COMMIT], check=True)
            audit(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
