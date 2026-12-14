#!/usr/bin/env python3
"""Apply the Etapa 277 VS-as-ES pipeline-context patch to pinned public sources.

Only edits temporary clones of PSBC and Vulkan-PS4. No game data, AOT, ROMs,
keys, or private reports are read. All anchors are checked before any write.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

PSBC_REPO = "https://github.com/PS4-OpenGNM/opengnm-psbc.git"
PSBC_COMMIT = "28697f007862427ebec54388ec972ce6e3545912"
ICD_REPO = "https://github.com/PS4-OpenGNM/vulkan-ps4.git"
ICD_COMMIT = "f4d940b723771b3fe637e8ac0704bb5d6ab19622"

CONTEXT_TYPE = """typedef struct {
    PsbcStage next_stage; /* PSBC_STAGE_NONE keeps the legacy standalone default. */
} PsbcCompileContext;

"""

PSBC_HEADER_REPLACEMENTS = [
    (
        """typedef struct {
    PsbcTarget  target;
    PsbcStage   stage;
    const char* entrypoint;  /* Default: "main" */
    bool        optimise;    /* Default: true */
} PsbcCompileOptions;""",
        """typedef struct {
    PsbcTarget  target;
    PsbcStage   stage;
    const char* entrypoint;  /* Default: "main" */
    bool        optimise;    /* Default: true */
} PsbcCompileOptions;

""" + CONTEXT_TYPE.rstrip(),
    ),
    (
        """PsbcResult psbc_compile_shader(
    const uint32_t*       spirv,
    size_t                spirv_size,
    const PsbcCompileOptions* opts,
    PsbcShaderOutput*     out
);""",
        """/* Context-aware entry point. For a Vertex shader, next_stage may be
 * PSBC_STAGE_FRAGMENT or PSBC_STAGE_GEOMETRY. Geometry selects VS-as-ES
 * before RADV shader-info and ACO. */
PsbcResult psbc_compile_shader_ex(
    const uint32_t*       spirv,
    size_t                spirv_size,
    const PsbcCompileOptions* opts,
    const PsbcCompileContext* context,
    PsbcShaderOutput*     out
);

/* Backward-compatible entry point; preserves the standalone default graph. */
PsbcResult psbc_compile_shader(
    const uint32_t*       spirv,
    size_t                spirv_size,
    const PsbcCompileOptions* opts,
    PsbcShaderOutput*     out
);""",
    ),
]

PSBC_SOURCE_REPLACEMENTS = [
    (
        """PsbcResult psbc_compile_shader(
    const uint32_t*       spirv,
    size_t                spirv_size,
    const PsbcCompileOptions* opts,
    PsbcShaderOutput*     out
) {""",
        """PsbcResult psbc_compile_shader_ex(
    const uint32_t*       spirv,
    size_t                spirv_size,
    const PsbcCompileOptions* opts,
    const PsbcCompileContext* context,
    PsbcShaderOutput*     out
) {""",
    ),
    (
        """    mesa_shader_stage mesa_stage = psbc_to_mesa_stage(opts->stage);
    if (mesa_stage == MESA_SHADER_NONE)
        return PSBC_RESULT_UNSUPPORTED_STAGE;

    /* Ensure library is initialized */""",
        """    mesa_shader_stage mesa_stage = psbc_to_mesa_stage(opts->stage);
    if (mesa_stage == MESA_SHADER_NONE)
        return PSBC_RESULT_UNSUPPORTED_STAGE;

    /* Resolve the successor before RADV shader-info, arguments, or ACO. */
    PsbcStage output_psbc_stage = opts->stage;
    mesa_shader_stage resolved_next_stage = MESA_SHADER_NONE;
    switch (mesa_stage) {
    case MESA_SHADER_VERTEX:    resolved_next_stage = MESA_SHADER_FRAGMENT;  break;
    case MESA_SHADER_TESS_CTRL: resolved_next_stage = MESA_SHADER_TESS_EVAL; break;
    case MESA_SHADER_TESS_EVAL: resolved_next_stage = MESA_SHADER_FRAGMENT;  break;
    case MESA_SHADER_GEOMETRY:  resolved_next_stage = MESA_SHADER_FRAGMENT;  break;
    default:                    resolved_next_stage = MESA_SHADER_NONE;      break;
    }

    if (opts->stage == PSBC_STAGE_EXPORT) {
        /* Export Shader is the Vertex producer immediately before Geometry. */
        resolved_next_stage = MESA_SHADER_GEOMETRY;
        if (context && context->next_stage != PSBC_STAGE_NONE &&
            context->next_stage != PSBC_STAGE_GEOMETRY)
            return PSBC_RESULT_UNSUPPORTED_STAGE;
    } else if (context && context->next_stage != PSBC_STAGE_NONE) {
        if (opts->stage != PSBC_STAGE_VERTEX ||
            (context->next_stage != PSBC_STAGE_FRAGMENT &&
             context->next_stage != PSBC_STAGE_GEOMETRY))
            return PSBC_RESULT_UNSUPPORTED_STAGE;

        if (context->next_stage == PSBC_STAGE_GEOMETRY) {
            resolved_next_stage = MESA_SHADER_GEOMETRY;
            output_psbc_stage = PSBC_STAGE_EXPORT;
        } else {
            resolved_next_stage = MESA_SHADER_FRAGMENT;
        }
    }

    /* Ensure library is initialized */""",
    ),
    (
        """    /* Set next_stage based on the pipeline graph.
     * For standalone compilation we assume the simplest pipeline:
     *   VS → FS, VS → HS → DS → FS, VS → GS → FS
     */
    switch (mesa_stage) {
    case MESA_SHADER_VERTEX:    stage.next_stage = MESA_SHADER_FRAGMENT;     break;
    case MESA_SHADER_TESS_CTRL: stage.next_stage = MESA_SHADER_TESS_EVAL;    break;
    case MESA_SHADER_TESS_EVAL: stage.next_stage = MESA_SHADER_FRAGMENT;     break;
    case MESA_SHADER_GEOMETRY:  stage.next_stage = MESA_SHADER_FRAGMENT;     break;
    default:                    stage.next_stage = MESA_SHADER_NONE;         break;
    }""",
        """    /* The pipeline successor was resolved before shader-info initialization. */
    stage.next_stage = resolved_next_stage;""",
    ),
    (
        ".psbc_stage = opts->stage,",
        ".psbc_stage = output_psbc_stage,",
    ),
]

PSBC_COMPAT_WRAPPER = """

/* Preserve the original public API and its standalone compilation behavior. */
PsbcResult psbc_compile_shader(
    const uint32_t*       spirv,
    size_t                spirv_size,
    const PsbcCompileOptions* opts,
    PsbcShaderOutput*     out
) {
    return psbc_compile_shader_ex(spirv, spirv_size, opts, NULL, out);
}
"""

ICD_PIPELINE_REPLACEMENTS = [
    (
        "#include <pm4/amdgfxregs.h>",
        """#include <pm4/amdgfxregs.h>

/* Cache namespace bit: same Vulkan Vertex stage, distinct VS-as-ES binary. */
#define VK_PS4_CACHE_STAGE_VARIANT_VS_AS_ES 0x80000000u""",
    ),
    (
        """VkResult vk_ps4_compile_shader_module(VkPs4ShaderModule *mod, VkShaderStageFlagBits stage,
                                      const VkAllocationCallbacks *alloc,""",
        """VkResult vk_ps4_compile_shader_module(VkPs4ShaderModule *mod, VkShaderStageFlagBits stage,
                                      bool vertex_as_es,
                                      const VkAllocationCallbacks *alloc,""",
    ),
    (
        """        /* Process shader stages */
        bool compile_ok = true;""",
        """        /* Resolve only the supported direct VS->GS graph. A GS after
         * tessellation needs TES-as-ES and remains fail-closed here. */
        bool pipeline_has_geometry_stage = false;
        bool pipeline_has_tessellation_stage = false;
        for (uint32_t gs = 0; gs < ci->stageCount; gs++) {
            if (ci->pStages[gs].stage == VK_SHADER_STAGE_GEOMETRY_BIT)
                pipeline_has_geometry_stage = true;
            if (ci->pStages[gs].stage == VK_SHADER_STAGE_TESSELLATION_CONTROL_BIT ||
                ci->pStages[gs].stage == VK_SHADER_STAGE_TESSELLATION_EVALUATION_BIT)
                pipeline_has_tessellation_stage = true;
        }

        /* Process shader stages */
        bool compile_ok = !(pipeline_has_geometry_stage && pipeline_has_tessellation_stage);
        if (!compile_ok)
            vk_ps4_log("CreateGraphicsPipelines: tessellation+Geometry successor is not implemented");""",
    ),
    (
        """for (uint32_t s = 0; s < ci->stageCount; s++) {""",
        """for (uint32_t s = 0; compile_ok && s < ci->stageCount; s++) {""",
    ),
    (
        """            const VkPipelineShaderStageCreateInfo *stage = &ci->pStages[s];
            VkPs4ShaderModule *mod = (VkPs4ShaderModule *)stage->module;

            void *binary = NULL;""",
        """            const VkPipelineShaderStageCreateInfo *stage = &ci->pStages[s];
            VkPs4ShaderModule *mod = (VkPs4ShaderModule *)stage->module;
            const bool vertex_as_es =
                stage->stage == VK_SHADER_STAGE_VERTEX_BIT && pipeline_has_geometry_stage;
            const uint32_t cache_stage = (uint32_t)stage->stage |
                (vertex_as_es ? VK_PS4_CACHE_STAGE_VARIANT_VS_AS_ES : 0u);

            void *binary = NULL;""",
    ),
    (
        """cache_hash = vk_ps4_pipeline_cache_hash(mod->binary, mod->binary_size,
                                                        (uint32_t)stage->stage);""",
        """cache_hash = vk_ps4_pipeline_cache_hash(mod->binary, mod->binary_size,
                                                        cache_stage);""",
    ),
    (
        """cached_binary = vk_ps4_pipeline_cache_lookup(pipelineCache, cache_hash,
                                                             (uint32_t)stage->stage,
                                                             &cached_size);""",
        """cached_binary = vk_ps4_pipeline_cache_lookup(pipelineCache, cache_hash,
                                                             cache_stage,
                                                             &cached_size);""",
    ),
    (
        """mod, stage->stage, alloc, &binary, &binary_size, &metadata""",
        """mod, stage->stage, vertex_as_es, alloc, &binary, &binary_size, &metadata""",
    ),
    (
        """vk_ps4_pipeline_cache_insert(pipelineCache, cache_hash,
                                                 (uint32_t)stage->stage,""",
        """vk_ps4_pipeline_cache_insert(pipelineCache, cache_hash,
                                                 cache_stage,""",
    ),
    (
        """mod, ci->stage.stage, alloc, &binary, &binary_size, &metadata""",
        """mod, ci->stage.stage, false, alloc, &binary, &binary_size, &metadata""",
    ),
]

ICD_SHADER_REPLACEMENTS = [
    (
        """VkResult vk_ps4_compile_shader_module(VkPs4ShaderModule *mod, VkShaderStageFlagBits stage,
                                      const VkAllocationCallbacks *alloc,""",
        """VkResult vk_ps4_compile_shader_module(VkPs4ShaderModule *mod, VkShaderStageFlagBits stage,
                                      bool vertex_as_es,
                                      const VkAllocationCallbacks *alloc,""",
    ),
    (
        """    opts.entrypoint = "main";
    opts.optimise = true;

    /* Determine stage */""",
        """    opts.entrypoint = "main";
    opts.optimise = true;

    PsbcCompileContext compile_context = {0};
    if (vertex_as_es) {
        if (stage != VK_SHADER_STAGE_VERTEX_BIT)
            return VK_ERROR_FEATURE_NOT_PRESENT;
        compile_context.next_stage = PSBC_STAGE_GEOMETRY;
    }

    /* Determine stage */""",
    ),
    (
        """case VK_SHADER_STAGE_VERTEX_BIT: opts.stage = PSBC_STAGE_VERTEX; stage_name = "VS"; break;""",
        """case VK_SHADER_STAGE_VERTEX_BIT:
        opts.stage = PSBC_STAGE_VERTEX;
        stage_name = vertex_as_es ? "VS_AS_ES" : "VS";
        break;""",
    ),
    (
        """PsbcResult result = psbc_compile_shader(
        mod->binary,        /* SPIR-V data */
        mod->binary_size,   /* SPIR-V size */
        &opts,
        &output
    );""",
        """PsbcResult result = psbc_compile_shader_ex(
        mod->binary,        /* SPIR-V data */
        mod->binary_size,   /* SPIR-V size */
        &opts,
        &compile_context,
        &output
    );""",
    ),
    (
        """    (void)stage;
    (void)out_metadata;""",
        """    (void)stage;
    (void)vertex_as_es;
    (void)out_metadata;""",
    ),
]

def _has_symlink_component(path: Path) -> bool:
    absolute = Path(os.path.abspath(path))
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _prepare(root: Path, relative: str, replacements: list[tuple[str, str]], append: str = ""):
    root = Path(os.path.abspath(root))
    if _has_symlink_component(root) or not root.is_dir():
        raise ValueError("SOURCE_ROOT_NOT_REAL_DIRECTORY")
    path = root / relative
    if _has_symlink_component(path) or not path.is_file():
        raise ValueError("SOURCE_FILE_NOT_REGULAR:" + relative)
    original = path.read_text(encoding="utf-8")
    updated = original
    changes = 0
    for before, after in replacements:
        if after in updated:
            continue
        if updated.count(before) != 1:
            raise ValueError("SOURCE_ANCHOR_DRIFT:" + relative)
        updated = updated.replace(before, after, 1)
        changes += 1
    if append and append.strip() not in updated:
        updated = updated.rstrip() + append + "\n"
        changes += 1
    return path, updated, changes


def apply(psbc_root: Path, icd_root: Path) -> int:
    # Validate every file and every anchor before writing any file.
    plan = [
        _prepare(psbc_root, "libpsbc/psbc_compile.h", PSBC_HEADER_REPLACEMENTS),
        _prepare(psbc_root, "libpsbc/psbc_compile.c", PSBC_SOURCE_REPLACEMENTS, PSBC_COMPAT_WRAPPER),
        _prepare(icd_root, "src/vk_ps4_pipeline.c", ICD_PIPELINE_REPLACEMENTS),
        _prepare(icd_root, "src/vk_ps4_shader.c", ICD_SHADER_REPLACEMENTS),
    ]
    for path, _, changes in plan:
        if changes:
            temp = path.with_name(path.name + ".etapa277.tmp")
            if temp.exists() or temp.is_symlink():
                raise ValueError("TEMP_PATH_EXISTS:" + path.name)

    for path, updated, changes in plan:
        if changes:
            temp = path.with_name(path.name + ".etapa277.tmp")
            temp.write_text(updated, encoding="utf-8")
            os.replace(temp, path)
    return sum(changes for _, _, changes in plan)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--psbc-root", type=Path, required=True)
    parser.add_argument("--icd-root", type=Path, required=True)
    args = parser.parse_args()
    try:
        changes = apply(args.psbc_root, args.icd_root)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        print("LINGSHU277_VS_ES_CONTEXT_PATCH=FAILED:" + str(error), flush=True)
        return 2
    print(f"LINGSHU277_VS_ES_CONTEXT_PATCH=PASS_CHANGES={changes}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
