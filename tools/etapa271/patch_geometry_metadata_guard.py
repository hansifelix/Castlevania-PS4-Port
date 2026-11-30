#!/usr/bin/env python3
"""Apply a fail-closed Geometry metadata bounds guard to pinned vulkan-ps4 source."""
from pathlib import Path
import os

SOURCE = "src/vk_ps4_pipeline.c"
OLD_GEOMETRY_CASE = """                case VK_SHADER_STAGE_GEOMETRY_BIT: {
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
                }"""
NEW_GEOMETRY_CASE = """                case VK_SHADER_STAGE_GEOMETRY_BIT: {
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
                }"""
GEOMETRY_PATCH = (OLD_GEOMETRY_CASE, NEW_GEOMETRY_CASE)

class PatchError(RuntimeError):
    pass

def apply_patch(root):
    root = Path(root)
    if root.is_symlink():
        raise PatchError("symlinked source root rejected")
    path = root / SOURCE
    if path.is_symlink() or not path.is_file():
        raise PatchError("missing or symlinked pinned source")
    text = path.read_text(encoding="utf-8")
    if NEW_GEOMETRY_CASE in text:
        return 0
    if text.count(OLD_GEOMETRY_CASE) != 1:
        raise PatchError("upstream Geometry case drift; refusing patch")
    updated = text.replace(OLD_GEOMETRY_CASE, NEW_GEOMETRY_CASE)
    tmp = path.with_name(path.name + ".etapa271.tmp")
    if tmp.exists() or tmp.is_symlink():
        raise PatchError("temporary patch path already exists")
    tmp.write_text(updated, encoding="utf-8")
    os.replace(tmp, path)
    return 1

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("upstream_root")
    args = parser.parse_args()
    try:
        changed = apply_patch(args.upstream_root)
        print(f"LINGSHU271_GEOMETRY_METADATA_PATCH={'APPLIED' if changed else 'ALREADY_APPLIED'}")
    except PatchError as exc:
        print(f"LINGSHU271_GEOMETRY_METADATA_PATCH=FAILED:{exc}")
        raise SystemExit(2)
