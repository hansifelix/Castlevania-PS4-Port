#!/usr/bin/env python3
"""Fail closed when pinned NVN runtime sees an unsupported SPIR-V shader stage.

This patches only a temporary upstream checkout used by the PS4 compile smoke.
It never edits user/game data and refuses source drift or symlinked inputs.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

PATCHES = {
    "runtime/src/nvn/nvn_spirv_reflect.cpp": (
        """out.stage = model == 0 ? ShaderStage::Vertex : model == 4 ? ShaderStage::Fragment
                            : model == 5 ? ShaderStage::Compute : ShaderStage::Unknown;""",
        """out.stage = model == 0 ? ShaderStage::Vertex : model == 4 ? ShaderStage::Fragment
                            : model == 5 ? ShaderStage::Compute : ShaderStage::Unknown;
                if (out.stage == ShaderStage::Unknown) return fail("unsupported SPIR-V execution model");""",
    ),
    "runtime/src/nvn/nvn_pipeline.cpp": (
        """VkShaderStageFlags stage_bit(ShaderStage s) {
    return s == ShaderStage::Vertex     ? VK_SHADER_STAGE_VERTEX_BIT
           : s == ShaderStage::Fragment ? VK_SHADER_STAGE_FRAGMENT_BIT
                                        : VK_SHADER_STAGE_COMPUTE_BIT;
}""",
        """VkShaderStageFlags stage_bit(ShaderStage s) {
    switch (s) {
        case ShaderStage::Vertex: return VK_SHADER_STAGE_VERTEX_BIT;
        case ShaderStage::Fragment: return VK_SHADER_STAGE_FRAGMENT_BIT;
        case ShaderStage::Compute: return VK_SHADER_STAGE_COMPUTE_BIT;
        case ShaderStage::Unknown: return 0;
    }
    return 0;
}""",
    ),
    "runtime/src/nvn/nvn_draw.cpp": (
        """    const ShaderInfo* vs = nullptr;
    const ShaderInfo* fs = nullptr;
    for (const ShaderInfo* s : *shaders) {""",
        """    for (const ShaderInfo* s : *shaders) {
        if (!s || s->stage == ShaderStage::Unknown) {
            log("nvn: draw rejected: unsupported shader stage");
            return false;
        }
    }
    const ShaderInfo* vs = nullptr;
    const ShaderInfo* fs = nullptr;
    for (const ShaderInfo* s : *shaders) {""",
    ),
    "runtime/src/nvn/nvn_program_bindings.h": (
        """inline const std::vector<const ShaderInfo*>* graphics_program_shaders(const StagePrograms& programs) {
    thread_local std::vector<const ShaderInfo*> result;
    result.clear();
    constexpr ShaderStage stages[] = {ShaderStage::Vertex, ShaderStage::Fragment};
    for (unsigned stage = 0; stage < 2; stage++) {
        const auto* shaders = programs[stage] ? program_shaders(programs[stage]) : nullptr;
        if (shaders) for (const auto* shader : *shaders)
            if (shader->stage == stages[stage]) { result.push_back(shader); break; }
    }
    return &result;
}""",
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
    ),

    "src/vk_ps4_pipeline.c": (
        """                case VK_SHADER_STAGE_GEOMETRY_BIT: {
                    /* GS shader binary: GnmShaderCommonData + GnmGsStageRegisters.
                     * NOTE: The current psbc compiler maps GS to GNM_SHADER_VERTEX
                     * with a GnmVsShader header. Only extract GS registers when
                     * the shader type is actually GNM_SHADER_GEOMETRY. */
                    if (metadata.type == GNM_SHADER_GEOMETRY) {
                        const uint8_t *stage_ptr = (const uint8_t *)metadata.stage;
                        const GnmGsStageRegisters *gs_regs =
                            (const GnmGsStageRegisters *)(stage_ptr + sizeof(GnmShaderCommonData));
                        pipe->gs_regs = *gs_regs;
                        pipe->has_gs = true;
                        if (metadata.shadercode) {
                            sceGnmGsRegsSetAddress(&pipe->gs_regs,
                                (void *)metadata.shadercode);
                        }
                    }
                    /* Store the module regardless — it may be used later
                     * when the compiler properly outputs GS binaries */
                    pipe->gs_module = mod;
                    break;
                }""",
        """                case VK_SHADER_STAGE_GEOMETRY_BIT: {
                    /* Geometry metadata is fail-closed: validate the actual
                     * binary range and GNM stage-header size before reading
                     * registers. Some metadata implementations report only
                     * the common-header size for GS, so use headersizedwords. */
                    bool gs_metadata_ok = false;
                    const GnmGsShader *gs = NULL;
                    const void *gs_code = NULL;
                    size_t gs_code_size = 0;
                    if (binary && binary_size && metadata.type == GNM_SHADER_GEOMETRY &&
                        metadata.fileheader && metadata.stage) {
                        const uintptr_t binary_begin = (uintptr_t)binary;
                        if (binary_size <= UINTPTR_MAX - binary_begin) {
                            const uintptr_t binary_end = binary_begin + binary_size;
                            const uintptr_t fileheader = (uintptr_t)metadata.fileheader;
                            const uintptr_t stage = (uintptr_t)metadata.stage;
                            if (fileheader >= binary_begin && fileheader <= binary_end &&
                                sizeof(GnmShaderFileHeader) <= binary_end - fileheader &&
                                metadata.fileheader->magic == GNM_SHADER_FILE_HEADER_ID &&
                                stage == fileheader + sizeof(GnmShaderFileHeader) &&
                                stage <= binary_end) {
                                const size_t stage_offset = (size_t)(stage - binary_begin);
                                const size_t header_bytes =
                                    (size_t)metadata.fileheader->headersizedwords * 4u;
                                if (header_bytes >= sizeof(GnmGsShader) &&
                                    header_bytes <= binary_size - stage_offset) {
                                    gs = (const GnmGsShader *)metadata.stage;
                                    const size_t table_bytes =
                                        (size_t)gs->common.numinputusageslots * sizeof(GnmInputUsageSlot) +
                                        (size_t)gs->numinputsemantics * sizeof(GnmVertexInputSemantic) +
                                        (size_t)gs->numexportsemantics * sizeof(GnmVertexExportSemantic);
                                    const size_t required_header_bytes =
                                        (sizeof(GnmGsShader) + table_bytes + 3u) & ~3u;
                                    const size_t code_offset =
                                        (size_t)gs->registers.spishaderpgmlogs;
                                    const size_t derived_code_size =
                                        (size_t)gs->common.shadersize +
                                        (size_t)gs->common.embeddedconstantbufferdqwords * 16u;
                                    gs_code_size = metadata.shadercodesize ?
                                        (size_t)metadata.shadercodesize : derived_code_size;
                                    const uintptr_t expected_code = stage + code_offset;
                                    if (header_bytes >= required_header_bytes &&
                                        code_offset >= header_bytes &&
                                        code_offset <= binary_size - stage_offset &&
                                        gs_code_size != 0 &&
                                        gs_code_size <= binary_size - stage_offset - code_offset &&
                                        (!metadata.shadercode ||
                                         (uintptr_t)metadata.shadercode == expected_code)) {
                                        gs_code = metadata.shadercode ?
                                            metadata.shadercode : (const void *)expected_code;
                                        gs_metadata_ok = true;
                                    }
                                }
                            }
                        }
                    }
                    if (gs_metadata_ok) {
                        pipe->gs_regs = gs->registers;
                        pipe->has_gs = true;
                        sceGnmGsRegsSetAddress(&pipe->gs_regs, (void *)gs_code);
                    } else {
                        pipe->has_gs = false;
                        vk_ps4_log("geometry shader metadata rejected: invalid/truncated GNM header");
                    }
                    /* Store the module regardless — fail-closed draw guard
                     * still rejects unsupported Geometry before layout. */
                    pipe->gs_module = mod;
                    break;
                }""",
    ),

}

class PatchError(Exception):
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
    for relative, (before, after) in PATCHES.items():
        path = real_root / relative
        if has_symlink_component(path) or not path.is_file():
            raise PatchError("UPSTREAM_SOURCE_NOT_SAFE")
        text = path.read_text(encoding="utf-8")
        if after in text:
            prepared.append((path, text, False))
            continue
        if text.count(before) != 1:
            raise PatchError("PINNED_SOURCE_ANCHOR_DRIFT")
        prepared.append((path, text.replace(before, after, 1), True))
    # Validate every source before writing any of them.
    for path, text, changed in prepared:
        if changed:
            temp = path.with_name(path.name + ".kazuma258.tmp")
            if temp.exists() or temp.is_symlink():
                raise PatchError("TEMP_PATH_EXISTS")
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, path)
    return sum(changed for _, _, changed in prepared)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    args = parser.parse_args()
    try:
        changed = apply_patch(args.upstream)
    except (OSError, PatchError) as exc:
        reason = str(exc) if isinstance(exc, PatchError) else type(exc).__name__
        print("KAZUMA_ETAPA258_PATCH=FAILED:" + reason, flush=True)
        return 2
    print(f"KAZUMA_ETAPA258_PATCH=PASS_FILES={len(PATCHES)}_CHANGED={changed}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
