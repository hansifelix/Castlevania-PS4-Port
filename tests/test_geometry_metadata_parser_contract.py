#!/usr/bin/env python3
"""Cross-layer contract test: PSBC's pinned wrapped GS layout -> OpenGNM parser -> production guard."""
from pathlib import Path
import argparse
import os
import subprocess
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.etapa271.patch_geometry_metadata_guard import GEOMETRY_PATCH

PSBC_SHA = "28697f007862427ebec54388ec972ce6e3545912"
OPENGNM_SHA = "4b295ca54c82c83acf308d1c646a2dfa9ae57350"

def check_psbc_source(root: Path) -> None:
    source = (root / "libpsbc/psbc_compile.c").read_text(encoding="utf-8")
    required = (
        "case PSBC_STAGE_GEOMETRY:",
        ".headersizedwords = shspecificsize / 4",
        ".spishaderpgmlogs = shspecificsize",
        ".shadersize =\n                        codesize + sizeof(GnmShaderBinaryInfo)",
        "memcpy(buf + offset, newcode, codesize);",
        ".length = codesize",
    )
    missing = [item for item in required if item not in source]
    if missing:
        raise SystemExit("PSBC pinned source contract drift: " + repr(missing))

def build_and_run(opengnm_root: Path, psbc_root: Path, opengnm_lib: Path) -> None:
    case = GEOMETRY_PATCH[1]
    marker = "case VK_SHADER_STAGE_GEOMETRY_BIT:"
    if case.count(marker) != 1:
        raise SystemExit("production Geometry guard anchor is not unique")

    prefix = r'''
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "gnm_helpers.h"
#include "gnm_shaderbinary.h"
#include "pssl_types.h"

#ifndef VK_SHADER_STAGE_GEOMETRY_BIT
#define VK_SHADER_STAGE_GEOMETRY_BIT 0x00000008u
#endif

typedef struct {
    GnmGsStageRegisters gs_regs;
    bool has_gs;
    void *gs_module;
} Pipeline;

static unsigned log_count;
static void vk_ps4_log(const char *fmt, ...) {
    (void)fmt;
    ++log_count;
}

static void run_production_guard(const void *binary, size_t binary_size,
                                 GnmShaderMetadata metadata,
                                 Pipeline *pipe, void *mod) {
    switch (VK_SHADER_STAGE_GEOMETRY_BIT) {
'''
    suffix = r'''
    default:
        break;
    }
}

static uint8_t *make_psbc_wrapped_geometry(size_t *out_size,
                                           size_t *out_header_bytes,
                                           unsigned input_slots,
                                           unsigned input_semantics,
                                           unsigned export_semantics) {
    enum { kCodeSize = 32 };
    const size_t table_bytes =
        input_slots * sizeof(GnmInputUsageSlot) +
        input_semantics * sizeof(GnmVertexInputSemantic) +
        export_semantics * sizeof(GnmVertexExportSemantic);
    const size_t header_bytes =
        (sizeof(GnmGsShader) + table_bytes + 3u) & ~(size_t)3u;
    const size_t container_code_size =
        sizeof(GnmShaderFileHeader) + header_bytes + kCodeSize +
        sizeof(GnmShaderBinaryInfo);
    const size_t total_size =
        sizeof(PsslBinaryHeader) + container_code_size +
        sizeof(PsslBinaryParamInfo);

    uint8_t *blob = (uint8_t *)calloc(1, total_size);
    if (!blob) return NULL;

    PsslBinaryHeader *pssl = (PsslBinaryHeader *)blob;
    pssl->shadertype = PSSL_SHADER_VS; /* PSBC's GS PSSL mapping */
    pssl->codetype = PSSL_CODE_ISA;
    pssl->codesize = (uint32_t)container_code_size;

    GnmShaderFileHeader *fileheader =
        (GnmShaderFileHeader *)(blob + sizeof(PsslBinaryHeader));
    fileheader->magic = GNM_SHADER_FILE_HEADER_ID;
    fileheader->vermajor = 7;
    fileheader->verminor = 2;
    fileheader->type = GNM_SHADER_GEOMETRY;
    fileheader->headersizedwords = (uint8_t)(header_bytes / 4u);
    fileheader->targetgpumodes = GNM_TARGETGPUMODE_BASE;

    GnmGsShader *gs = (GnmGsShader *)(
        (uint8_t *)fileheader + sizeof(GnmShaderFileHeader));
    gs->common.shadersize = kCodeSize + sizeof(GnmShaderBinaryInfo);
    gs->common.numinputusageslots = (uint8_t)input_slots;
    gs->registers.spishaderpgmlogs = (uint32_t)header_bytes;
    gs->registers.vgtgsoutprimtype = 0x5au;
    gs->registers.vgtgsinstancecnt = 0x33u;
    gs->numinputsemantics = (uint8_t)input_semantics;
    gs->numexportsemantics = (uint8_t)export_semantics;

    uint8_t *tables = (uint8_t *)gs + sizeof(GnmGsShader);
    for (size_t i = 0; i < table_bytes; ++i)
        tables[i] = (uint8_t)(0x20u + (unsigned)i);

    uint8_t *code = (uint8_t *)gs + header_bytes;
    memset(code, 0xa5, kCodeSize);

    GnmShaderBinaryInfo *info = (GnmShaderBinaryInfo *)(
        blob + sizeof(PsslBinaryHeader) + container_code_size -
        sizeof(GnmShaderBinaryInfo));
    memcpy(info->signature, GNM_SHADER_BINARY_INFO_MAGIC, 7);
    info->version = 7;
    info->type = GNM_SHB_GS;
    info->length = kCodeSize;
    info->numinputusageslots = (uint8_t)input_slots;

    *out_size = total_size;
    *out_header_bytes = header_bytes;
    return blob;
}

static int parse_geometry(uint8_t *blob, size_t size,
                          GnmShaderMetadata *metadata) {
    memset(metadata, 0, sizeof(*metadata));
    return (int)sceGnmShaderBinaryGetMetadata(blob, size, metadata);
}

static int expect_guard_rejects(uint8_t *blob, size_t size,
                                GnmShaderMetadata metadata, void *mod) {
    Pipeline pipe = {0};
    log_count = 0;
    run_production_guard(blob, size, metadata, &pipe, mod);
    return (!pipe.has_gs && pipe.gs_module == mod && log_count == 1) ? 0 : 1;
}

int main(void) {
    size_t blob_size = 0, header_bytes = 0;
    uint8_t *blob = make_psbc_wrapped_geometry(&blob_size, &header_bytes, 2, 3, 2);
    if (!blob) return 1;

    GnmShaderMetadata metadata;
    if (parse_geometry(blob, blob_size, &metadata) != GNM_ERROR_OK) return 2;

    const uint8_t *expected_code =
        (const uint8_t *)metadata.stage + header_bytes;
    if (metadata.type != GNM_SHADER_GEOMETRY ||
        metadata.fileheader != (const GnmShaderFileHeader *)(
            blob + sizeof(PsslBinaryHeader)) ||
        metadata.stage != (const uint8_t *)metadata.fileheader +
            sizeof(GnmShaderFileHeader) ||
        metadata.shadercode != NULL ||
        metadata.shadercodesize != 32u ||
        metadata.stagesize != sizeof(GnmShaderCommonData) ||
        metadata.numinputusageslots != 2u) return 3;

    int mod_storage = 17;
    void *mod = &mod_storage;
    Pipeline pipe = {0};
    log_count = 0;
    run_production_guard(blob, blob_size, metadata, &pipe, mod);
    if (!pipe.has_gs || pipe.gs_module != mod || log_count != 0 ||
        pipe.gs_regs.vgtgsoutprimtype != 0x5au ||
        pipe.gs_regs.vgtgsinstancecnt != 0x33u ||
        pipe.gs_regs.spishaderpgmlogs !=
            (uint32_t)((uintptr_t)expected_code >> 8) ||
        pipe.gs_regs.spishaderpgmhigs !=
            (uint32_t)((uintptr_t)expected_code >> 40)) return 4;

    /* OpenGNM's current generic parser accepts the common GS header but
       intentionally leaves shadercode unset; the production guard must
       reject incomplete or inconsistent stage metadata before dereference. */
    GnmShaderFileHeader *fh =
        (GnmShaderFileHeader *)(blob + sizeof(PsslBinaryHeader));
    GnmGsShader *gs = (GnmGsShader *)(
        (uint8_t *)fh + sizeof(GnmShaderFileHeader));
    GnmShaderBinaryInfo *info = (GnmShaderBinaryInfo *)(
        blob + sizeof(PsslBinaryHeader) + ((PsslBinaryHeader *)blob)->codesize -
        sizeof(GnmShaderBinaryInfo));

    fh->headersizedwords = (uint8_t)(sizeof(GnmShaderCommonData) / 4u);
    if (parse_geometry(blob, blob_size, &metadata) != GNM_ERROR_OK ||
        expect_guard_rejects(blob, blob_size, metadata, mod)) return 5;

    fh->headersizedwords = (uint8_t)(header_bytes / 4u);
    gs->registers.spishaderpgmlogs = (uint32_t)header_bytes - 4u;
    if (parse_geometry(blob, blob_size, &metadata) != GNM_ERROR_OK ||
        expect_guard_rejects(blob, blob_size, metadata, mod)) return 6;

    gs->registers.spishaderpgmlogs = (uint32_t)header_bytes;
    info->length = 0x00ffffffu;
    if (parse_geometry(blob, blob_size, &metadata) != GNM_ERROR_OK ||
        expect_guard_rejects(blob, blob_size, metadata, mod)) return 7;

    info->length = 32u;
    if (parse_geometry(blob, blob_size, &metadata) != GNM_ERROR_OK) return 8;
    metadata.shadercode = expected_code + 1;
    if (expect_guard_rejects(blob, blob_size, metadata, mod)) return 9;

    size_t large_size = 0, large_header_bytes = 0;
    uint8_t *large = make_psbc_wrapped_geometry(
        &large_size, &large_header_bytes, 255, 255, 255);
    if (!large) return 10;
    GnmShaderMetadata large_metadata;
    if (parse_geometry(large, large_size, &large_metadata) != GNM_ERROR_OK)
        return 11;
    GnmShaderFileHeader *large_fh =
        (GnmShaderFileHeader *)(large + sizeof(PsslBinaryHeader));
    if ((size_t)large_fh->headersizedwords * 4u >= large_header_bytes)
        return 12; /* PSBC's uint8 header-size field wrapped at 255 dwords. */
    Pipeline large_pipe = {0};
    log_count = 0;
    run_production_guard(large, large_size, large_metadata, &large_pipe, mod);
    if (large_pipe.has_gs || large_pipe.gs_module != mod || log_count != 1)
        return 13; /* truncated table declaration must fail closed. */
    free(large);

    free(blob);
    puts("LINGSHU273_PSBc_OPENGNM_GEOMETRY_METADATA=PASS_REAL_PARSER_AND_PRODUCTION_GUARD_6_CASES");
    return 0;
}
'''
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "geometry_parser_contract.c"
        executable = Path(tmp) / "geometry_parser_contract"
        source.write_text(prefix + case + suffix, encoding="utf-8")
        cc = os.environ.get("CC", "cc")
        command = [
            cc, "-std=c11", "-Wall", "-Wextra", "-Werror",
            "-I", str(opengnm_root / "include"),
            "-I", str(psbc_root / "include"),
            str(source), str(opengnm_lib), "-lm", "-lpthread",
            "-o", str(executable),
        ]
        subprocess.run(command, check=True)
        subprocess.run([str(executable)], check=True)

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--opengnm-root", required=True)
    parser.add_argument("--psbc-root", required=True)
    parser.add_argument("--opengnm-lib", required=True)
    args = parser.parse_args()
    opengnm_root = Path(args.opengnm_root).resolve()
    psbc_root = Path(args.psbc_root).resolve()
    opengnm_lib = Path(args.opengnm_lib).resolve()
    check_psbc_source(psbc_root)
    build_and_run(opengnm_root, psbc_root, opengnm_lib)

if __name__ == "__main__":
    main()
