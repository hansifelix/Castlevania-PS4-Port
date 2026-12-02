#!/usr/bin/env python3
"""Host contract tests for the production Geometry-stage patch."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.etapa274.patch_geometry_stage_runtime import PATCHES  # noqa: E402


def after_for(path: str, token: str) -> str:
    for _, after in PATCHES[path]:
        if token in after:
            return after
    raise AssertionError("production patch anchor missing: " + path + " / " + token)


def main() -> int:
    compiler = shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++") or shutil.which("c++")
    if not compiler:
        raise SystemExit("CXX_COMPILER_NOT_FOUND")

    selector = after_for("runtime/src/nvn/nvn_program_bindings.h", "graphics_program_shaders(")
    pipeline = "\n".join(after for _, after in PATCHES["runtime/src/nvn/nvn_pipeline.cpp"])
    draw = "\n".join(after for _, after in PATCHES["runtime/src/nvn/nvn_draw.cpp"])
    pipeline_header = "\n".join(after for _, after in PATCHES["runtime/src/nvn/nvn_pipeline.h"])
    shader_header = after_for("runtime/src/nvn/nvn_shaders.h", "enum class ShaderStage")
    shader_source = after_for("runtime/src/nvn/nvn_shaders.cpp", "case ShaderStage::Geometry")
    stage_bit = after_for("runtime/src/nvn/nvn_pipeline.cpp", "VkShaderStageFlags stage_bit(")
    stage_bit_match = re.search(r"VkShaderStageFlags stage_bit\(ShaderStage s\) \{.*?\n\}", stage_bit, re.S)
    if not stage_bit_match:
        raise SystemExit("GEOMETRY_STAGE_BIT_PATCH_MISSING")

    required = (
        "VkPipelineShaderStageCreateInfo stages[3]{};",
        "for (const ShaderInfo* s : {key.vs, key.gs, key.fs}) {",
        "unwritten_inputs(key.gs ? key.gs : key.vs, key.fs)",
    )
    if any(item not in pipeline for item in required):
        raise SystemExit("GEOMETRY_PIPELINE_INTEGRATION_CONTRACT_MISSING")
    if "const ShaderInfo* gs = nullptr;" not in draw or "key.vs = vs, key.fs = fs, key.gs = gs;" not in draw:
        raise SystemExit("GEOMETRY_DRAW_PIPELINE_KEY_MISSING")
    if ("if (gs)" not in draw or "Geometry requires verified ES export-shader support" not in draw:
        raise SystemExit("GEOMETRY_ES_BACKEND_GATE_MISSING")
    if "const ShaderInfo* gs = nullptr;" not in pipeline_header or "Compute, Geometry };" not in shader_header:
        raise SystemExit("GEOMETRY_STAGE_TYPE_OR_KEY_MISSING")
    if 'case ShaderStage::Geometry: return "geometry";' not in shader_source:
        raise SystemExit("GEOMETRY_STAGE_NAME_MISSING")

    preamble = r"""#include <array>
#include <cstddef>
#include <cstdint>
#include <vector>
enum class ShaderStage : uint8_t { Unknown, Vertex, Fragment, Compute, Geometry };
using VkShaderStageFlags = uint32_t;
constexpr VkShaderStageFlags VK_SHADER_STAGE_VERTEX_BIT = 0x00000001;
constexpr VkShaderStageFlags VK_SHADER_STAGE_GEOMETRY_BIT = 0x00000008;
constexpr VkShaderStageFlags VK_SHADER_STAGE_FRAGMENT_BIT = 0x00000010;
constexpr VkShaderStageFlags VK_SHADER_STAGE_COMPUTE_BIT = 0x00000020;
struct ShaderInfo { ShaderStage stage; };
struct StagePrograms { std::array<uint64_t, 6> slots{}; uint64_t operator[](size_t n) const { return slots[n]; } };
static const ShaderInfo vertex{ShaderStage::Vertex};
static const ShaderInfo fragment{ShaderStage::Fragment};
static const ShaderInfo geometry{ShaderStage::Geometry};
static const ShaderInfo wrong{ShaderStage::Compute};
static const std::vector<const ShaderInfo*> vertex_program{&vertex};
static const std::vector<const ShaderInfo*> fragment_program{&fragment};
static const std::vector<const ShaderInfo*> geometry_program{&geometry};
static const std::vector<const ShaderInfo*> wrong_program{&wrong};
static const std::vector<const ShaderInfo*> empty_program{};
const std::vector<const ShaderInfo*>* program_shaders(uint64_t id) {
    if (id == 1) return &vertex_program;
    if (id == 2) return &fragment_program;
    if (id == 3) return &geometry_program;
    if (id == 4) return &wrong_program;
    if (id == 5) return &empty_program;
    return nullptr;
}
"""
    source = preamble + selector + "\n" + stage_bit_match.group(0) + r"""
int main() {
    if (stage_bit(ShaderStage::Vertex) != VK_SHADER_STAGE_VERTEX_BIT) return 1;
    if (stage_bit(ShaderStage::Fragment) != VK_SHADER_STAGE_FRAGMENT_BIT) return 2;
    if (stage_bit(ShaderStage::Compute) != VK_SHADER_STAGE_COMPUTE_BIT) return 3;
    if (stage_bit(ShaderStage::Geometry) != VK_SHADER_STAGE_GEOMETRY_BIT) return 4;
    if (stage_bit(ShaderStage::Unknown) != 0 || stage_bit(static_cast<ShaderStage>(255)) != 0) return 5;

    StagePrograms normal;
    normal.slots[0] = 1; normal.slots[1] = 2;
    auto* result = graphics_program_shaders(normal);
    if (!result || result->size() != 2 || (*result)[0] != &vertex || (*result)[1] != &fragment) return 6;

    StagePrograms with_geometry = normal;
    with_geometry.slots[2] = 3;
    result = graphics_program_shaders(with_geometry);
    if (!result || result->size() != 3 || (*result)[2] != &geometry) return 7;

    StagePrograms bad_geometry = normal;
    bad_geometry.slots[2] = 4;
    result = graphics_program_shaders(bad_geometry);
    if (!result || result->size() != 3 || (*result)[2] != nullptr) return 8;

    for (size_t unsupported = 3; unsupported <= 4; ++unsupported) {
        StagePrograms bad = with_geometry;
        bad.slots[unsupported] = 5;
        result = graphics_program_shaders(bad);
        if (!result || result->size() != 4 || (*result)[3] != nullptr) return int(unsupported) + 8;
    }

    StagePrograms compute = with_geometry;
    compute.slots[5] = 5;
    result = graphics_program_shaders(compute);
    if (!result || result->size() != 3 || (*result)[2] != &geometry) return 15;

    result = graphics_program_shaders(normal);
    if (!result || result->size() != 2) return 16; // no stale GS after thread-local vector reuse
    return 0;
}
"""
    with tempfile.TemporaryDirectory(prefix="kazuma-etapa274-") as td:
        root = Path(td)
        src, exe = root / "geometry_contract.cpp", root / "geometry_contract"
        src.write_text(source, encoding="utf-8")
        subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)

    print("LINGSHU274_GEOMETRY_STAGE_CONTRACT=PASS_STAGE_FLAG_SELECTOR_PIPELINE_KEY_FS_INTERFACE_ES_GATE_FAILCLOSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
