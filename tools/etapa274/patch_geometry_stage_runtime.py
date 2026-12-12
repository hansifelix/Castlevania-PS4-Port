#!/usr/bin/env python3
"""Apply experimental NVN Geometry-stage support to a temporary pinned runtime checkout.

The patch is deliberately narrow: Geometry is enabled; Tessellation remains fail-closed.
No game assets, AOT objects, ROMs, keys, or private reports are read by this patcher.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

PATCHES = {
    "runtime/src/nvn/nvn_shaders.h": [
        (
            "enum class ShaderStage : uint8_t { Unknown, Vertex, Fragment, Compute };",
            "enum class ShaderStage : uint8_t { Unknown, Vertex, Fragment, Compute, Geometry };",
        ),
    ],
    "runtime/src/nvn/nvn_spirv_reflect.cpp": [
        (
            """out.stage = model == 0 ? ShaderStage::Vertex : model == 4 ? ShaderStage::Fragment
                            : model == 5 ? ShaderStage::Compute : ShaderStage::Unknown;
                if (out.stage == ShaderStage::Unknown) return fail("unsupported SPIR-V execution model");""",
            """out.stage = model == 0 ? ShaderStage::Vertex : model == 4 ? ShaderStage::Fragment
                            : model == 3 ? ShaderStage::Geometry : model == 5 ? ShaderStage::Compute : ShaderStage::Unknown;
                if (out.stage == ShaderStage::Unknown) return fail("unsupported SPIR-V execution model");""",
        ),
    ],
    "runtime/src/nvn/nvn_shaders.cpp": [
        (
            """    case ShaderStage::Compute: return "compute";
    default: return "unknown";""",
            """    case ShaderStage::Compute: return "compute";
    case ShaderStage::Geometry: return "geometry";
    default: return "unknown";""",
        ),
    ],
    "runtime/src/nvn/nvn_pipeline.cpp": [
        (
            """VkShaderStageFlags stage_bit(ShaderStage s) {
    switch (s) {
        case ShaderStage::Vertex: return VK_SHADER_STAGE_VERTEX_BIT;
        case ShaderStage::Fragment: return VK_SHADER_STAGE_FRAGMENT_BIT;
        case ShaderStage::Compute: return VK_SHADER_STAGE_COMPUTE_BIT;
        case ShaderStage::Unknown: return 0;
    }
    return 0;
}""",
            """VkShaderStageFlags stage_bit(ShaderStage s) {
    switch (s) {
        case ShaderStage::Vertex: return VK_SHADER_STAGE_VERTEX_BIT;
        case ShaderStage::Fragment: return VK_SHADER_STAGE_FRAGMENT_BIT;
        case ShaderStage::Compute: return VK_SHADER_STAGE_COMPUTE_BIT;
        case ShaderStage::Geometry: return VK_SHADER_STAGE_GEOMETRY_BIT;
        case ShaderStage::Unknown: return 0;
    }
    return 0;
}""",
        ),
        ("VkPipelineShaderStageCreateInfo stages[2]{};", "VkPipelineShaderStageCreateInfo stages[3]{};"),
        (
            "uint32_t unwritten = unwritten_inputs(key.vs, key.fs);",
            "uint32_t unwritten = unwritten_inputs(key.gs ? key.gs : key.vs, key.fs);",
        ),
        (
            "for (const ShaderInfo* s : {key.vs, key.fs}) {",
            "for (const ShaderInfo* s : {key.vs, key.gs, key.fs}) {",
        ),
    ],
    "runtime/src/nvn/nvn_pipeline.h": [
        (
            """struct PipelineKey {
    const ShaderInfo* vs = nullptr;
    const ShaderInfo* fs = nullptr;""",
            """struct PipelineKey {
    const ShaderInfo* vs = nullptr;
    const ShaderInfo* fs = nullptr;
    const ShaderInfo* gs = nullptr;""",
        ),
        (
            "uint32_t unwritten_inputs(const ShaderInfo* vs, const ShaderInfo* fs);",
            "uint32_t unwritten_inputs(const ShaderInfo* producer, const ShaderInfo* fs);",
        ),
    ],
    "runtime/src/nvn/nvn_program_bindings.h": [
        (
            """inline const std::vector<const ShaderInfo*>* graphics_program_shaders(const StagePrograms& programs) {
    thread_local std::vector<const ShaderInfo*> result;
    result.clear();
    constexpr ShaderStage stages[] = {ShaderStage::Vertex, ShaderStage::Fragment};
    for (unsigned stage = 0; stage < 2; stage++) {
        const auto* shaders = programs[stage] ? program_shaders(programs[stage]) : nullptr;
        if (shaders) for (const auto* shader : *shaders)
            if (shader->stage == stages[stage]) { result.push_back(shader); break; }
    }
    // NVN slots 2-4 are Geometry/Tessellation, unsupported by this backend.
    // Keep a null sentinel so draw() rejects instead of silently dropping a bound stage.
    for (unsigned stage = 2; stage < 5; stage++)
        if (programs[stage]) { result.push_back(nullptr); break; }
    return &result;
}""",
            """inline const std::vector<const ShaderInfo*>* graphics_program_shaders(const StagePrograms& programs) {
    thread_local std::vector<const ShaderInfo*> result;
    result.clear();
    constexpr ShaderStage stages[] = {ShaderStage::Vertex, ShaderStage::Fragment};
    for (unsigned stage = 0; stage < 2; stage++) {
        const auto* shaders = programs[stage] ? program_shaders(programs[stage]) : nullptr;
        if (shaders) for (const auto* shader : *shaders)
            if (shader && shader->stage == stages[stage]) { result.push_back(shader); break; }
    }

    // NVN slot 2 is Geometry. Include it only when the bound program really exposes a Geometry shader.
    if (programs[2]) {
        bool found_geometry = false;
        const auto* shaders = program_shaders(programs[2]);
        if (shaders) for (const auto* shader : *shaders)
            if (shader && shader->stage == ShaderStage::Geometry) {
                result.push_back(shader);
                found_geometry = true;
                break;
            }
        if (!found_geometry) result.push_back(nullptr);
    }

    // NVN slots 3-4 are Tessellation Control/Evaluation and remain unsupported.
    for (unsigned stage = 3; stage < 5; stage++)
        if (programs[stage]) { result.push_back(nullptr); break; }
    return &result;
}""",
        ),
    ],
    "runtime/src/nvn/nvn_draw.cpp": [
        (
            """    const ShaderInfo* vs = nullptr;
    const ShaderInfo* fs = nullptr;
    for (const ShaderInfo* s : *shaders) {
        if (s->stage == ShaderStage::Vertex) vs = s;
        if (s->stage == ShaderStage::Fragment) fs = s;
    }""",
            """    const ShaderInfo* vs = nullptr;
    const ShaderInfo* gs = nullptr;
    const ShaderInfo* fs = nullptr;
    for (const ShaderInfo* s : *shaders) {
        if (s->stage == ShaderStage::Vertex) vs = s;
        if (s->stage == ShaderStage::Geometry) gs = s;
        if (s->stage == ShaderStage::Fragment) fs = s;
    }
    // The pinned PS4 ICD still compiles a Vulkan Vertex stage as PSBC_STAGE_VERTEX.
    // A GS pipeline needs that same SPIR-V compiled as PSBC_STAGE_EXPORT (ES).
    // Keep draws fail-closed until the ICD has a verified ES compile/cache path.
    if (gs) {
        log("nvn: draw rejected: Geometry requires verified ES export-shader support");
        return false;
    }""",
        ),
        ("key.vs = vs, key.fs = fs;", "key.vs = vs, key.fs = fs, key.gs = gs;"),
    ],
}

class PatchError(RuntimeError):
    pass


def has_symlink_component(path: Path) -> bool:
    absolute = Path(os.path.abspath(path))
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            return True
    return False


def apply_patch(root: Path) -> int:
    root = Path(os.path.abspath(root))
    if has_symlink_component(root) or not root.is_dir():
        raise PatchError("UPSTREAM_ROOT_NOT_SAFE")
    real_root = root.resolve(strict=True)
    prepared = []
    total_changes = 0
    for relative, replacements in PATCHES.items():
        path = real_root / relative
        if has_symlink_component(path) or not path.is_file():
            raise PatchError("UPSTREAM_SOURCE_NOT_SAFE")
        text = path.read_text(encoding="utf-8")
        changed = False
        for before, after in replacements:
            if after in text:
                continue
            if text.count(before) != 1:
                raise PatchError("PINNED_SOURCE_ANCHOR_DRIFT:" + relative)
            text = text.replace(before, after, 1)
            changed = True
            total_changes += 1
        prepared.append((path, text, changed))

    # Validate every destination before writing any source.
    for path, _, changed in prepared:
        if changed:
            temp = path.with_name(path.name + ".etapa274.tmp")
            if temp.exists() or temp.is_symlink():
                raise PatchError("TEMP_PATH_EXISTS:" + path.name)

    for path, text, changed in prepared:
        if changed:
            temp = path.with_name(path.name + ".etapa274.tmp")
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, path)
    return total_changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    args = parser.parse_args()
    try:
        changed = apply_patch(args.upstream)
    except (OSError, PatchError) as exc:
        reason = str(exc) if isinstance(exc, PatchError) else type(exc).__name__
        print("LINGSHU274_GEOMETRY_STAGE_PATCH=FAILED:" + reason, flush=True)
        return 2
    print(f"LINGSHU274_GEOMETRY_STAGE_PATCH=PASS_PATCHES={sum(len(v) for v in PATCHES.values())}_CHANGES={changed}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
